"""Private object storage for Digital Studio renders.

Two interchangeable backends with the same methods:
- ``LocalStorage``: a folder on disk, for local runs, the demo and tests. Its
  short-lived links are HMAC-signed tokens served by ``GET /studio-files/{token}``.
- ``S3Storage``: a private S3-compatible bucket (Cloudflare R2). Links are
  presigned GET URLs.

``STUDIO_STORAGE=local`` with ``STUDIO_LOCAL_STORAGE_DIR`` selects local storage;
otherwise ``STUDIO_S3_BUCKET`` (and ``STUDIO_S3_ENDPOINT_URL``) select S3.
Bucket names, endpoints and credentials are never logged or returned.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

LINK_TTL_SECONDS = 300
KEY = re.compile(r"^[a-z0-9][a-z0-9/_.-]{0,250}$")
CHUNK = 1024 * 1024


class StorageError(RuntimeError):
    pass


@dataclass
class StoredObject:
    key: str
    size: int
    last_modified: datetime


def check_key(key: str) -> str:
    if not KEY.fullmatch(key) or ".." in key or "//" in key:
        raise StorageError("Invalid object key")
    return key


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def disposition(kind: str, filename: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "-", filename)[:120] or "leia-reel.mp4"
    return f'{"attachment" if kind == "attachment" else "inline"}; filename="{safe}"'


# ------------------------------------------------------------------ local


def _signing_key() -> bytes:
    secret = os.getenv("STUDIO_LOCAL_URL_SECRET") or os.getenv("JWT_SECRET")
    if not secret:
        raise StorageError("Set STUDIO_LOCAL_URL_SECRET or JWT_SECRET to sign local links")
    return hmac.new(secret.encode(), b"leia-studio-local-link", hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_local(key: str, kind: str, filename: str, ttl: int, now: float | None = None) -> tuple[str, int]:
    expires = int((now or time.time()) + ttl)
    payload = _b64(json.dumps({"k": check_key(key), "e": expires, "d": kind, "n": filename},
                              separators=(",", ":")).encode())
    signature = _b64(hmac.new(_signing_key(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}", expires


def verify_local(token: str, now: float | None = None) -> dict:
    try:
        payload, signature = token.split(".", 1)
        expected = _b64(hmac.new(_signing_key(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        data = json.loads(_unb64(payload))
        check_key(data["k"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError, StorageError):
        raise StorageError("Invalid link") from None
    if data["e"] < (now or time.time()):
        raise StorageError("Link expired")
    return data


class LocalStorage:
    kind = "local"

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if self.root not in path.parents:
            raise StorageError("Invalid object key")
        return path

    def put_file(self, key: str, source: Path, content_type: str, sha256: str) -> None:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".partial")
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)  # readers never see a half-written object

    def sha256(self, key: str) -> tuple[str, int]:
        path = self.path(key)
        if not path.is_file():
            raise StorageError("Object not found")
        return file_sha256(path), path.stat().st_size

    def download(self, key: str, target: Path) -> None:
        path = self.path(key)
        if not path.is_file():
            raise StorageError("Object not found")
        shutil.copyfile(path, target)

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def delete(self, key: str) -> None:
        path = self.path(key)
        path.unlink(missing_ok=True)

    def list(self, prefix: str):
        base = self.root / prefix
        if not base.exists():
            return
        for path in sorted(base.rglob("*")):
            if path.is_file() and not path.name.endswith(".partial"):
                stat = path.stat()
                yield StoredObject(path.relative_to(self.root).as_posix(), stat.st_size,
                                   datetime.fromtimestamp(stat.st_mtime, timezone.utc))

    def signed_url(self, key: str, *, kind: str, filename: str, ttl: int = LINK_TTL_SECONDS) -> tuple[str, int]:
        token, expires = sign_local(key, kind, filename, ttl)
        return f"/studio-files/{token}", expires


# ------------------------------------------------------------------ S3 / R2


class S3Storage:
    kind = "s3"

    def __init__(self, bucket: str, endpoint_url: str | None = None, client=None):
        self.bucket = bucket
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client("s3", endpoint_url=endpoint_url, config=Config(
                connect_timeout=5, read_timeout=120, retries={"total_max_attempts": 2}))
        self.client = client

    def _call(self, name, **kwargs):
        try:
            return getattr(self.client, name)(Bucket=self.bucket, **kwargs)
        except Exception as error:  # botocore errors: never leak bucket or endpoint
            raise StorageError(f"Storage {name} failed ({type(error).__name__})") from None

    def put_file(self, key: str, source: Path, content_type: str, sha256: str) -> None:
        with Path(source).open("rb") as body:
            self._call("put_object", Key=check_key(key), Body=body, ContentType=content_type,
                       ContentLength=Path(source).stat().st_size, Metadata={"sha256": sha256})

    def sha256(self, key: str) -> tuple[str, int]:
        response = self._call("get_object", Key=check_key(key))
        digest, size = hashlib.sha256(), 0
        for block in response["Body"].iter_chunks(CHUNK):
            digest.update(block)
            size += len(block)
        return digest.hexdigest(), size

    def download(self, key: str, target: Path) -> None:
        response = self._call("get_object", Key=check_key(key))
        with Path(target).open("wb") as out:
            for block in response["Body"].iter_chunks(CHUNK):
                out.write(block)

    def exists(self, key: str) -> bool:
        try:
            self._call("head_object", Key=check_key(key))
            return True
        except StorageError:
            return False

    def delete(self, key: str) -> None:
        self._call("delete_object", Key=check_key(key))

    def list(self, prefix: str):
        token = None
        while True:
            kwargs = {"Prefix": prefix, **({"ContinuationToken": token} if token else {})}
            page = self._call("list_objects_v2", **kwargs)
            for item in page.get("Contents", []):
                yield StoredObject(item["Key"], int(item["Size"]), item["LastModified"])
            if not page.get("IsTruncated"):
                return
            token = page.get("NextContinuationToken")

    def signed_url(self, key: str, *, kind: str, filename: str, ttl: int = LINK_TTL_SECONDS) -> tuple[str, int]:
        try:
            url = self.client.generate_presigned_url("get_object", ExpiresIn=ttl, Params={
                "Bucket": self.bucket, "Key": check_key(key),
                "ResponseContentType": "video/mp4",
                "ResponseContentDisposition": disposition(kind, filename),
                "ResponseCacheControl": "private, no-store",
            })
        except Exception as error:
            raise StorageError(f"Could not sign link ({type(error).__name__})") from None
        return url, int(time.time() + ttl)


def get_storage():
    mode = os.getenv("STUDIO_STORAGE", "").strip().lower()
    if mode == "local":
        root = os.getenv("STUDIO_LOCAL_STORAGE_DIR")
        if not root:
            raise StorageError("Set STUDIO_LOCAL_STORAGE_DIR for local storage")
        return LocalStorage(Path(root))
    bucket = os.getenv("STUDIO_S3_BUCKET")
    if mode in ("", "s3") and bucket:
        return S3Storage(bucket, os.getenv("STUDIO_S3_ENDPOINT_URL"))
    raise StorageError("Studio storage is not configured")
