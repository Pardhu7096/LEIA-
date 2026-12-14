"""Dependency-free checker for the small JSON Schema subset the Owner OS summary contracts use.

Supported keywords: type, const, enum, required, properties, additionalProperties (bool or schema),
minimum, maximum, minLength, maxLength, pattern. Annotation keywords ($schema, $id, title, description,
$comment, examples) are ignored. Any other keyword raises, so a schema can never rely on a rule this
checker would silently skip.

    python contracts/schema_check.py contracts/owner-os-summary/v1/leia.schema.json response.json
"""
import json
import re
import sys

ANNOTATIONS = {"$schema", "$id", "title", "description", "$comment", "examples"}
SUPPORTED = {"type", "const", "enum", "required", "properties", "additionalProperties", "minimum", "maximum",
             "minLength", "maxLength", "pattern"} | ANNOTATIONS


def _is_type(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "integer":  # JSON integers only: 5.0 and booleans are not integers here
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    raise ValueError(f"unsupported type {name!r}")


def errors(schema: dict, value, path: str = "$") -> list[str]:
    """Return every violation as 'path: reason'. An empty list means the value conforms."""
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise ValueError(f"{path}: schema uses unsupported keywords {sorted(unknown)}")
    out: list[str] = []
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, t) for t in types):
            return [f"{path}: expected {'/'.join(types)}"]
    if "const" in schema and value != schema["const"]:
        out.append(f"{path}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: must be one of {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            out.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            out.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{path}: does not match {schema['pattern']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            out.append(f"{path}: above {schema['maximum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{path}: missing required {key!r}")
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                out.extend(errors(props[key], item, f"{path}.{key}"))
            elif extra is False:
                out.append(f"{path}: unexpected field {key!r}")
            elif isinstance(extra, dict):
                out.extend(errors(extra, item, f"{path}.{key}"))
    return out


def load(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    found = errors(load(sys.argv[1]), load(sys.argv[2]))
    print("\n".join(found) if found else "OK: conforms to the contract")
    raise SystemExit(1 if found else 0)
