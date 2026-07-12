import json
from pathlib import Path

from .config import SKILL_ROOT
from .errors import MMBError


SCHEMA_DIR = SKILL_ROOT / "assets" / "schemas"


def load_schema(name):
    path = SCHEMA_DIR / (name + ".schema.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MMBError("MMB_SCHEMA_LOAD", "configuration", "Cannot load schema {}".format(name),
                       details={"reason": str(exc)})


def _type_ok(value, expected):
    mapping = {
        "object": dict,
        "array": list,
        "string": str,
        "boolean": bool,
        "integer": int,
        "number": (int, float),
        "null": type(None),
    }
    if expected == "integer" and isinstance(value, bool):
        return False
    if expected == "number" and isinstance(value, bool):
        return False
    return isinstance(value, mapping[expected])


def _validate(value, schema, path, errors):
    expected = schema.get("type")
    if expected:
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(_type_ok(value, item) for item in expected_types):
            errors.append("{}: expected {}, got {}".format(path, expected_types, type(value).__name__))
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append("{}: value is not one of {}".format(path, schema["enum"]))
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        errors.append("{}: string is too short".format(path))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append("{}: array has too few items".format(path))
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                _validate(item, item_schema, "{}[{}]".format(path, index), errors)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for required in schema.get("required", []):
            if required not in value:
                errors.append("{}: missing required property {}".format(path, required))
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    errors.append("{}: unexpected property {}".format(path, key))
        for key, child in value.items():
            if key in properties:
                _validate(child, properties[key], "{}.{}".format(path, key), errors)


def validate(value, schema_name):
    errors = []
    _validate(value, load_schema(schema_name), "$", errors)
    if errors:
        raise MMBError(
            "MMB_SCHEMA_INVALID", "configuration",
            "Value does not satisfy the {} schema".format(schema_name),
            recovery_actions=["Correct the structured JSON and retry."],
            details={"errors": errors[:50]},
        )
    return value


def _candidate_objects(text):
    candidates = []
    start = None
    depth = 0
    quoted = False
    escaped = False
    for index, char in enumerate(text):
        if start is None:
            if char == "{":
                start = index
                depth = 1
                quoted = False
                escaped = False
            continue
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                candidates.append(text[start:index + 1])
                start = None
    return candidates


def extract_json_objects(text):
    objects = []
    for candidate in _candidate_objects(text):
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                objects.append(value)
        except json.JSONDecodeError:
            continue
    return objects


def parse_structured_output(text, schema_name):
    parsed_candidates = []
    try:
        outer = json.loads(text)
        if isinstance(outer, dict):
            for key in ("structured_output", "structuredOutput", "output", "result", "text"):
                nested = outer.get(key)
                if isinstance(nested, dict):
                    parsed_candidates.append(nested)
                elif isinstance(nested, str):
                    try:
                        nested_value = json.loads(nested)
                        if isinstance(nested_value, dict):
                            parsed_candidates.append(nested_value)
                    except json.JSONDecodeError:
                        pass
            parsed_candidates.append(outer)
    except json.JSONDecodeError:
        pass
    parsed_candidates.extend(extract_json_objects(text))
    valid = []
    seen = set()
    for candidate in parsed_candidates:
        key = json.dumps(candidate, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        try:
            validate(candidate, schema_name)
            valid.append(candidate)
        except MMBError:
            continue
    if len(valid) != 1:
        raise MMBError(
            "MMB_PROVIDER_JSON", "provider",
            "Provider output contained {} unambiguous valid objects; expected one.".format(len(valid)),
            exit_code=3,
            recovery_actions=["Retry once with the same schema.", "Inspect the redacted provider output."],
        )
    return valid[0]
