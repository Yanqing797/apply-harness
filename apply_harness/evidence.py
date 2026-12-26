"""Only a receipt read through the trusted browser boundary can establish a result."""
from dataclasses import dataclass
from hashlib import sha256

from .types import canonical, digest, strict_json

WINDOW = 900


@dataclass(frozen=True)
class Observation:
    raw: bytes
    checksum: str

    @classmethod
    def from_bytes(cls, raw):
        return cls(raw, sha256(raw).hexdigest())


def verify(observation, intent, check, now, *, absent=False):
    if (type(observation) is not Observation or type(observation.raw) is not bytes or
            len(observation.raw) > 65536 or sha256(observation.raw).hexdigest() != observation.checksum):
        return False
    try:
        proof = strict_json(observation.raw)
        if set(proof) != {"source", "kind", "status", "key", "attempt", "observed_at", "action"}:
            return False
        source = canonical(proof["source"])
        expected = "absent" if absent else "submitted"
        stamp = proof["observed_at"]
        return (source == proof["source"] == intent["source"] and digest(source) == intent["key"]
                and proof["kind"] in ({"record"} if absent else {"receipt", "record"})
                and proof["status"] == expected and type(stamp) is int
                and intent["at"] <= stamp <= min(now, intent["at"] + WINDOW)
                and check["verdict"] == "PASS" and check["ref"] == intent["check"]
                and all(proof[key] == intent[key] == check[key]
                        for key in ("key", "attempt", "action")))
    except (KeyError, ValueError, TypeError, AttributeError):
        return False
