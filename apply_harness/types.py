"""Validated inputs and stable identities for one local user."""
from dataclasses import dataclass
from datetime import datetime, time, timezone
from hashlib import sha256
import json
import re
import unicodedata
from typing import Optional
from urllib.parse import unquote, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HOST = "jobs.example.com"
ORIGIN = "https://" + HOST


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=False).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def strict_json(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate key")
        return result

    def reject(_):
        raise ValueError("non-finite or fractional number")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject, parse_float=reject)


def parse_deadline(value, zone=""):
    if not isinstance(value, str):
        raise ValueError("invalid time")
    try:
        tz = timezone.utc if zone == "UTC" else ZoneInfo(zone) if zone else None
    except (ZoneInfoNotFoundError, OSError) as exc:
        raise ValueError("invalid zone") from exc
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value) and tz:
        return int(datetime.combine(datetime.fromisoformat(value).date(),
                                    time(23, 59, 59), tz).timestamp())
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)", value):
        raise ValueError("explicit time zone required")
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def clean(value):
    return isinstance(value, str) and value.strip() == value and all(
        unicodedata.category(c)[0] != "C" for c in value)


def canonical(url):
    if not clean(url) or not url or len(url) > 2048 or re.search(r"\s|\\|%(?!\w\w)", url):
        raise ValueError("bad address")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc.lower() not in (HOST, HOST + ":443"):
        raise ValueError("unapproved origin")
    decoded = unquote(url, errors="strict")
    if (not clean(decoded) or re.search(r"%(?![0-9a-fA-F]{2})|%(?:25|2f|5c|3f|23)", url, re.I)
            or any(piece in {".", ".."} for piece in unquote(parts.path).split("/"))
            or "//" in parts.path or "\\" in decoded
            or re.search(r"(?:^|[?&])(?:next|redirect|redirect_uri|return|url)=|://",
                         unquote(parts.fragment), re.I)):
        raise ValueError("ambiguous address")
    keep = []
    for item in parts.query.split("&") if parts.query else ():
        key = unquote(item.split("=", 1)[0]).lower()
        if key in {"next", "redirect", "redirect_uri", "return", "url"} or not key:
            raise ValueError("redirect")
        if key not in {"utm_source", "utm_medium", "utm_campaign"}:
            keep.append(item)
    path = re.sub(r"%([a-f0-9]{2})", lambda m: unquote(m[0]) if
                  re.fullmatch(r"[a-z0-9._~-]", unquote(m[0]), re.I)
                  else m[0].upper(), parts.path, flags=re.I)
    return urlunsplit(("https", HOST, path, "&".join(keep), parts.fragment))


@dataclass(frozen=True)
class Job:
    unit: str
    title: str
    url: str
    tenant: str = ""
    posting_id: str = ""
    group: str = ""
    batch: str = ""
    quota: Optional[int] = None
    scope: str = ""
    deadline: Optional[str] = None
    priority: int = 0
    zone: str = ""

    def __post_init__(self):
        canonical(self.url)
        for value in (self.unit, self.title, self.tenant, self.posting_id,
                      self.group, self.batch, self.scope, self.zone):
            if not clean(value) or len(value) > 128:
                raise ValueError("invalid field")
        if not self.unit or not self.title or self.scope not in {"", "unit", "group"}:
            raise ValueError("missing identity or invalid scope")
        if type(self.priority) is not int or not 0 <= self.priority <= 100:
            raise ValueError("invalid priority")
        if self.quota is not None and (type(self.quota) is not int or not 1 <= self.quota <= 100):
            raise ValueError("invalid limit")
        if self.deadline is not None:
            parse_deadline(self.deadline, self.zone)
        elif self.zone:
            raise ValueError("unused zone")

    @property
    def key(self):
        return digest(canonical(self.url))

    @property
    def detail(self):
        path = urlsplit(canonical(self.url)).path
        return (bool(re.fullmatch(r"/positions/[^/]+/?", path))
                and path.rstrip("/").split("/")[-1].casefold() not in {"list", "search", "index", "all"})

    @property
    def aliases(self):
        keys = {self.key}
        if self.tenant and self.posting_id:
            keys.add(digest([HOST, self.tenant, self.posting_id]))
        return keys

    @property
    def tenant_key(self):
        return digest([HOST, self.tenant]) if self.tenant else self.key

    @property
    def quota_key(self):
        subject = self.unit if self.scope == "unit" else self.group
        if self.scope and subject and self.batch and self.quota:
            return (self.scope, subject, self.batch)
        return None

    @property
    def due(self):
        return parse_deadline(self.deadline, self.zone) if self.deadline else None


def load_jobs(raw):
    data = strict_json(raw)
    if not isinstance(data, dict) or set(data) != {"jobs"} or not isinstance(data["jobs"], list):
        raise ValueError("invalid input")
    good, rejected = [], []
    for number, fields in enumerate(data["jobs"], 1):
        try:
            good.append(Job(**fields))
        except (ValueError, TypeError, OverflowError):
            rejected.append(number)
    return tuple(good), tuple(rejected)
