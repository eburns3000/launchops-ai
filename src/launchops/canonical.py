"""Fingerprints. The same content always gives the same hash, whatever the key order."""
import hashlib
import json
from decimal import Decimal


def _plain(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    raise TypeError(type(v))


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_plain)


def sha256(data) -> str:
    if not isinstance(data, bytes):
        data = (data if isinstance(data, str) else canonical(data)).encode()
    return hashlib.sha256(data).hexdigest()


def release_fingerprint(launch, evidence, ruleset) -> str:
    """Everything an approver is agreeing to. Change any of it and old approvals stop matching."""
    return sha256({
        "launch_id": launch["launch_id"],
        "app": launch["app"],
        "repo": launch["repo"],
        "commit": launch["commit"],
        "config": launch["config"],
        "environment": launch["environment"],
        "policy_mode": launch["policy_mode"],
        "owners": [launch["technical_owner"], launch["business_owner"]],
        "ruleset": ruleset,
        "evidence": sorted([e["requirement"], e["kind"], e["sha256"]] for e in evidence),
    })
