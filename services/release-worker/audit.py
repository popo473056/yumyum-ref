import json
import os
import uuid

import boto3

AUDIT_BUCKET = os.environ.get("RELEASE_AUDIT_BUCKET")
AUDIT_PREFIX = "data/audit/yumyum/releases"
REQUIRED_FIELDS = ("actor", "at", "action", "channel", "releaseId", "previousReleaseId")

s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "ap-northeast-2"))


def build_key(channel, at, record_id):
    day = at.strftime("%Y-%m-%d")
    stamp = at.strftime("%Y%m%dT%H%M%SZ")
    return f"{AUDIT_PREFIX}/{channel}/day={day}/{stamp}-{record_id}.json"


def write(record, *, client=None, bucket=None):
    for field in REQUIRED_FIELDS:
        if field not in record:
            raise ValueError(f"missing audit field: {field}")

    target_client = client or s3
    target_bucket = bucket or AUDIT_BUCKET
    if target_bucket is None:
        raise RuntimeError("RELEASE_AUDIT_BUCKET not configured")

    at = record["at"]
    record_id = uuid.uuid4().hex[:12]
    key = build_key(record["channel"], at, record_id)
    body_record = dict(record, at=at.strftime("%Y-%m-%dT%H:%M:%SZ"))
    body = json.dumps(body_record, sort_keys=True, ensure_ascii=False).encode("utf-8")
    target_client.put_object(Bucket=target_bucket, Key=key, Body=body)
    return key
