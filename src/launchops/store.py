"""DynamoDB access. Four tables, so that permissions can differ for each."""
import os
from decimal import Decimal
import json

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from .canonical import sha256


class Conflict(Exception):
    """Someone else got there first, or the item already exists."""


def _to_db(o):
    return json.loads(json.dumps(o), parse_float=Decimal)


def _from_db(o):
    if isinstance(o, list):
        return [_from_db(x) for x in o]
    if isinstance(o, dict):
        return {k: _from_db(v) for k, v in o.items()}
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    return o


class Table:
    def __init__(self, env):
        self.t = boto3.resource("dynamodb").Table(os.environ[env])

    def get(self, pk, sk):
        r = self.t.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=True)
        return _from_db(r["Item"]) if "Item" in r else None

    def query(self, pk, prefix="", reverse=False, limit=None):
        cond = Key("pk").eq(pk) & Key("sk").begins_with(prefix) if prefix else Key("pk").eq(pk)
        kw = dict(KeyConditionExpression=cond, ConsistentRead=True, ScanIndexForward=not reverse)
        if limit:
            return _from_db(self.t.query(Limit=limit, **kw)["Items"])
        out = []
        while True:
            r = self.t.query(**kw)
            out += r["Items"]
            if "LastEvaluatedKey" not in r:
                return _from_db(out)
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def create(self, pk, sk, item):
        """Write only if absent. This is what makes duplicates harmless."""
        self._put({**item, "pk": pk, "sk": sk}, Attr("pk").not_exists())

    def replace(self, item, field, expected):
        """Write only if `field` still holds the value we read."""
        self._put(item, Attr(field).eq(expected))

    def put(self, pk, sk, item):
        self.t.put_item(Item=_to_db({**item, "pk": pk, "sk": sk}))

    def _put(self, item, cond):
        try:
            self.t.put_item(Item=_to_db(item), ConditionExpression=cond)
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict(f"{item['pk']}/{item['sk']}") from e
            raise


class Audit:
    """Append-only, hash-chained log. Services may add and read; IAM denies update and delete."""

    def __init__(self):
        self.table = Table("AUDIT_TABLE")

    def append(self, launch_id, action, actor, now, detail=None):
        # hash what the database will hand back: it returns 0.0 as 0, which would look like tampering
        detail = _from_db(_to_db(json.loads(json.dumps(detail or {}, default=str))))
        for _ in range(20):
            last = self.table.query(launch_id, reverse=True, limit=1)
            seq, prev = (last[0]["seq"] + 1, last[0]["hash"]) if last else (1, "0" * 64)
            body = {"launch_id": launch_id, "seq": seq, "at": now.isoformat(), "action": action,
                    "actor": actor, "detail": detail, "prev": prev}
            try:
                self.table.create(launch_id, f"{seq:08d}", {**body, "hash": sha256(body)})
                return
            except Conflict:
                continue
        raise RuntimeError("audit log is too busy; refusing to continue without a record")

    def entries(self, launch_id):
        return self.table.query(launch_id)

    def verify(self, launch_id):
        """Return (intact, head hash). Any edit, gap or reorder breaks the chain."""
        prev = "0" * 64
        for i, e in enumerate(self.entries(launch_id), 1):
            body = {k: e[k] for k in ("launch_id", "seq", "at", "action", "actor", "detail", "prev")}
            if e["seq"] != i or e["prev"] != prev or e["hash"] != sha256(body):
                return False, prev
            prev = e["hash"]
        return True, prev
