import json
import re
import os
from pathlib import Path

from canonical_json import canonical_json

SCHEMA_DIR = Path(
    os.environ.get(
        "CONTENT_SCHEMA_DIR",
        Path(__file__).resolve().parents[2] / "packages" / "content-contract" / "schema",
    )
)

SCHEMA_FILES = [
    "common.schema.json",
    "ingredient.schema.json",
    "source.schema.json",
    "step.schema.json",
    "category.schema.json",
    "recipe.schema.json",
    "bundle.schema.json",
    "manifest.schema.json",
]


def load_documents(schema_dir=SCHEMA_DIR):
    documents = {}
    for name in SCHEMA_FILES:
        with open(schema_dir / name, encoding="utf-8") as fh:
            documents[name] = json.load(fh)
    return documents


def _deep_equals(a, b):
    return canonical_json(a) == canonical_json(b)


def _types_of(type_value):
    if isinstance(type_value, str):
        return [type_value]
    if isinstance(type_value, list):
        return type_value
    return None


def _is_type(type_name, value):
    if type_name == "object":
        return isinstance(value, dict)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "null":
        return value is None
    raise ValueError(f"unknown schema type: {type_name}")


class SchemaRegistry:
    def __init__(self, documents):
        self._documents = documents

    def validate(self, document_id, value):
        errors = []
        document = self._documents.get(document_id)
        if document is None:
            return [f"unknown schema: {document_id}"]
        self._check(document_id, document, value, "$", errors)
        return errors

    def _resolve(self, document_id, ref):
        hash_index = ref.find("#")
        target = ref if hash_index == -1 else ref[:hash_index]
        pointer = "" if hash_index == -1 else ref[hash_index + 1:]
        document = self._documents.get(target if target else document_id)
        if document is None:
            raise ValueError(f"unknown schema reference: {ref}")
        node = document
        for segment in pointer.split("/"):
            if segment == "":
                continue
            node = node[segment.replace("~1", "/")]
            if node is None:
                raise ValueError(f"unknown schema reference: {ref}")
        return node

    def _document_of(self, document_id, ref):
        hash_index = ref.find("#")
        target = ref if hash_index == -1 else ref[:hash_index]
        return target if target else document_id

    def _check(self, document_id, schema, value, path, errors):
        ref = schema.get("$ref")
        if isinstance(ref, str):
            self._check(self._document_of(document_id, ref), self._resolve(document_id, ref), value, path, errors)
            return

        if "const" in schema and not _deep_equals(schema["const"], value):
            errors.append(f"{path}: expected {canonical_json(schema['const'])}")
            return

        allowed = schema.get("enum")
        if isinstance(allowed, list) and not any(_deep_equals(option, value) for option in allowed):
            errors.append(f"{path}: not one of {canonical_json(allowed)}")
            return

        types = _types_of(schema.get("type"))
        if types is not None and not any(_is_type(t, value) for t in types):
            errors.append(f"{path}: expected type {'|'.join(types)}")
            return

        if isinstance(value, str):
            self._check_string(schema, value, path, errors)
        elif isinstance(value, bool):
            pass
        elif isinstance(value, (int, float)):
            self._check_number(schema, value, path, errors)
        elif isinstance(value, list):
            self._check_array(document_id, schema, value, path, errors)
        elif isinstance(value, dict):
            self._check_object(document_id, schema, value, path, errors)

    def _check_string(self, schema, value, path, errors):
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(value) < min_length:
            errors.append(f"{path}: shorter than {min_length}")
        max_length = schema.get("maxLength")
        if isinstance(max_length, int) and len(value) > max_length:
            errors.append(f"{path}: longer than {max_length}")
        pattern = schema.get("pattern")
        if isinstance(pattern, str) and re.search(pattern, value) is None:
            errors.append(f"{path}: does not match {pattern}")

    def _check_number(self, schema, value, path, errors):
        minimum = schema.get("minimum")
        if isinstance(minimum, (int, float)) and value < minimum:
            errors.append(f"{path}: below minimum {minimum}")
        maximum = schema.get("maximum")
        if isinstance(maximum, (int, float)) and value > maximum:
            errors.append(f"{path}: above maximum {maximum}")

    def _check_array(self, document_id, schema, value, path, errors):
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and len(value) < min_items:
            errors.append(f"{path}: fewer than {min_items} items")
        max_items = schema.get("maxItems")
        if isinstance(max_items, int) and len(value) > max_items:
            errors.append(f"{path}: more than {max_items} items")
        if schema.get("uniqueItems") is True:
            seen = set()
            for item in value:
                key = canonical_json(item)
                if key in seen:
                    errors.append(f"{path}: duplicate item {key}")
                seen.add(key)
        items = schema.get("items")
        if isinstance(items, dict):
            for i, item in enumerate(value):
                self._check(document_id, items, item, f"{path}[{i}]", errors)

    def _check_object(self, document_id, schema, value, path, errors):
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if key not in value:
                    errors.append(f"{path}: missing required field {key}")
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for key, item_value in value.items():
                property_schema = properties.get(key)
                if isinstance(property_schema, dict):
                    self._check(document_id, property_schema, item_value, f"{path}.{key}", errors)


_REGISTRY = None


def registry():
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = SchemaRegistry(load_documents())
    return _REGISTRY


def validate(document_id, value):
    return registry().validate(document_id, value)
