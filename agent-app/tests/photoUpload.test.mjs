import assert from "node:assert/strict";
import test from "node:test";
import { preparePhoto, uploadBatch, photoLimit, panoramaLimit } from "../src/lib/photoUpload.ts";

const asset = { width: 4000, height: 3000, uri: "file:///room.jpg" };
const original = new ArrayBuffer(40);
const jpeg = new ArrayBuffer(20);
const file = { size: original.byteLength, arrayBuffer: async () => original };
const large = { size: photoLimit + 1, arrayBuffer: async () => assert.fail("read large source") };
const never = async () => assert.fail("unexpected conversion");
const encode = async () => jpeg;

test("5 MiB boundary is preserved", async () => {
  const bytes = new ArrayBuffer(photoLimit);
  assert.equal(await preparePhoto(asset, { size: photoLimit, arrayBuffer: async () => bytes }, false, never), bytes);
});
test("landscape resized before reading source into JS", async () => {
  const calls = [];
  const output = await preparePhoto(asset, large, false, async (...args) => { calls.push(args); return jpeg; });
  assert.equal(output, jpeg);
  assert.deepEqual(calls, [[{ width: 2048 }, 0.86]]);
});
test("portrait retries set only height, decreasing quality and size", async () => {
  const calls = [];
  const result = await preparePhoto({ ...asset, height: 6000 }, large, false, async (...args) => {
    calls.push(args);
    return [null, new ArrayBuffer(photoLimit + 1), jpeg][calls.length - 1];
  });
  assert.equal(result, jpeg);
  assert.deepEqual(calls, [[{ height: 2048 }, 0.86], [{ height: 1600 }, 0.76], [{ height: 1280 }, 0.62]]);
});
test("HEIC extension, HEIF MIME and sequence converted without upscaling", async () => {
  for (const extra of [{ uri: "file:///x.HEIC?abc" }, { mimeType: "image/heif" }, { mimeType: "image/heic-sequence" }]) {
    const calls = [];
    assert.equal(await preparePhoto({ ...asset, ...extra, width: 800, height: 600 }, file, false, async (d) => {
      calls.push(d); return jpeg;
    }), jpeg);
    assert.deepEqual(calls, [{ width: 800 }]);
  }
});
test("HEIC decoder failure has a useful workaround", async () => {
  await assert.rejects(preparePhoto({ ...asset, fileName: "x.heic" }, file, false, async () => { throw Error(); }), /Export as JPEG/);
});
test("server pixel limits handled even for small files", async () => {
  for (const extra of [{ width: 12000 }, { width: 6000, mimeType: "image/webp" }]) {
    assert.equal(await preparePhoto({ ...asset, ...extra }, file, false, encode), jpeg);
  }
});
test("actual bytes checked even when metadata underreports", async () => {
  assert.equal(await preparePhoto(asset, { ...file, arrayBuffer: async () => new ArrayBuffer(photoLimit + 1) }, false, encode), jpeg);
});
test("bounded attempts never send oversized output", async () => {
  let attempts = 0;
  await assert.rejects(preparePhoto(asset, large, false, async () => { attempts++; return null; }), /still exceeds/);
  assert.equal(attempts, 3);
});
test("empty and unsupported inputs rejected", async () => {
  await assert.rejects(preparePhoto(asset, { ...file, size: 0 }, false, never), /Cannot read/);
  await assert.rejects(preparePhoto({ ...asset, mimeType: "image/gif" }, file, false, never), /JPEG/);
});
test("panorama at 12 MiB remains byte identical, larger files rejected", async () => {
  const bytes = new ArrayBuffer(panoramaLimit);
  assert.equal(await preparePhoto(asset, { size: panoramaLimit, arrayBuffer: async () => bytes }, true, never), bytes);
  await assert.rejects(preparePhoto(asset, { ...large, size: panoramaLimit + 1 }, true, never), /12 MB/);
});
test("local failure skipped, next photo only prepared after previous save", async () => {
  const events = [];
  const { saved, errors } = await uploadBatch([1, 2, 3], async (i) => {
    if (i === 2) throw Error("bad file");
    return new ArrayBuffer(i);
  }, async (bytes) => { await Promise.resolve(); events.push(bytes.byteLength); }, (s) => events.push(s), String);
  assert.equal(saved, 2);
  assert.match(errors[0], /2 of 3.*bad file/);
  assert.deepEqual(events, ["Preparing photo 1 of 3…", "Uploading photo 1 of 3…", 1,
    "Preparing photo 2 of 3…", "Preparing photo 3 of 3…", "Uploading photo 3 of 3…", 3]);
});
test("uncertain server response stops batch without retrying", async () => {
  let sent = 0;
  const result = await uploadBatch([1, 2, 3], encode, async () => {
    if (++sent === 2) throw Error("timeout");
  }, () => {}, String);
  assert.equal(result.saved, 1);
  assert.equal(sent, 2);
  assert.match(result.errors[0], /2 of 3.*Refresh/);
});
