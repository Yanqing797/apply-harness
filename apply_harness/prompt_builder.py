"""Keep rules constant. Resolve the strictly validated reference only on this machine."""
from .adapters.browser import SafePatch
from .types import clean, encode

PREFIX = (b"Map approved field labels to profile references only.\n"
          b"Return a structured proposal. Never authorize a submission.\n"
          b'{"field":"full_name","source":"profile.name"}\n'
          b"---INPUT---\n")
REFERENCES = {"full_name": "profile.name", "email": "profile.email"}


def build(job, fields):
    fields = tuple(fields)
    if (not fields or not all(type(f) is str and f in REFERENCES for f in fields)
            or len(set(fields)) != len(fields)):
        raise ValueError("unknown label")
    return PREFIX, encode({"fields": list(fields), "role": job.title})


def resolve(proposal, allowed, profile):
    if type(proposal) is not dict or set(proposal) != {"field", "source"}:
        raise ValueError("invalid proposal")
    field, source = proposal["field"], proposal["source"]
    if (type(field) is not str or type(source) is not str or field not in allowed
            or REFERENCES.get(field) != source):
        raise ValueError("invalid reference")
    value = profile.get(source.split(".")[1])
    if not clean(value) or not value or len(value) > 128:
        raise ValueError("invalid local value")
    return SafePatch(field, value)
