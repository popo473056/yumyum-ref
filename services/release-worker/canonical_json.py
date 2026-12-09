import hashlib
import json


def sort_keys(value):
    if isinstance(value, dict):
        return {key: sort_keys(value[key]) for key in sorted(value.keys())}
    if isinstance(value, list):
        return [sort_keys(item) for item in value]
    return value


def canonical_json(value):
    return json.dumps(sort_keys(value), ensure_ascii=False, separators=(",", ":"))


def canonical_bytes(value):
    return canonical_json(value).encode("utf-8")


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def canonical_digest(value):
    return sha256_hex(canonical_bytes(value))
