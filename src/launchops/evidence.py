"""Evidence lives in S3 and is never edited. The folder it sits in proves where it came from:
IAM lets people write only to uploads/ and confirmations/, and only the tester writes machine/."""
import json
import os
import uuid

import boto3

from .canonical import sha256
from .rules import BY_ID, SOURCES

PREFIX = {"machine": "machine", "upload": "uploads", "confirmation": "confirmations"}
MAX_BYTES = 200_000


def digest(e):
    return sha256({k: e[k] for k in ("requirement", "kind", "data", "submitted_by")})


class Evidence:
    def __init__(self):
        self.s3, self.bucket = boto3.client("s3"), os.environ["EVIDENCE_BUCKET"]

    def add(self, launch_id, requirement, kind, data, by, now):
        if requirement not in BY_ID or kind not in BY_ID[requirement]["kinds"]:
            raise ValueError("unknown requirement or evidence kind")
        if not isinstance(data, dict):
            raise ValueError("evidence must be a JSON object")
        e = {"requirement": requirement, "kind": kind, "data": data, "submitted_by": by, "submitted_at": now.isoformat()}
        body = json.dumps(e).encode()
        if len(body) > MAX_BYTES:
            raise ValueError("evidence is larger than 200 KB")
        key = f"{PREFIX[SOURCES[kind]]}/{launch_id}/{requirement}/{now:%Y%m%dT%H%M%S%f}-{uuid.uuid4().hex[:8]}.json"
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType="application/json")
        return {**e, "sha256": digest(e), "key": key, "source": SOURCES[kind]}

    def list(self, launch_id):
        out = []
        for source, prefix in PREFIX.items():
            for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=f"{prefix}/{launch_id}/"):
                for o in page.get("Contents", []):
                    e = json.loads(self.s3.get_object(Bucket=self.bucket, Key=o["Key"])["Body"].read())
                    # source comes from the folder, never from anything written inside the file
                    out.append({**e, "sha256": digest(e), "key": o["Key"], "source": source})
        return sorted(out, key=lambda e: e["submitted_at"])
