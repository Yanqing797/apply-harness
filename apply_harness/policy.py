"""Planning is pure. Only a successful reservation commits its counters."""
from dataclasses import asdict, dataclass
from typing import Optional, Tuple

from .types import HOST, Job, digest

DAY = 86400
BUSY = {"reserved", "filling", "review", "armed", "verifying"}
OCCUPIED = BUSY | {"unconfirmed", "confirmed", "prior"}
HELD = OCCUPIED | {"handoff", "closed_absent", "stalled"}
MAX_DAILY = 12
MIN_INTERVAL = 1


@dataclass(frozen=True)
class Plan:
    version: int
    inputs: str
    choices: Tuple[Job, ...]
    deferred: tuple
    resume_at: Optional[int]
    events: tuple


def rank(job):
    return -job.priority, job.due if job.due is not None else float("inf"), job.key


def groups(jobs, stored=()):
    """Only strong job keys are edges. Tenant keys scope waits, never identity."""
    links = {}
    for keys in stored:
        for key in keys:
            links.setdefault(key, set()).update(keys)
    by_url, tenants, units = {}, {}, {}
    for job in jobs:
        for alias in job.aliases:
            links.setdefault(alias, set()).update(job.aliases)
        by_url.setdefault(job.key, set()).update(job.aliases - {job.key})
        if job.tenant:
            tenants.setdefault(job.key, set()).add(job.tenant)
        units.setdefault(job.key, set()).add(job.unit)
    roots, conflict = {}, set()
    for key in links:
        if key in roots:
            continue
        pending, related = [key], set()
        while pending:
            item = pending.pop()
            if item not in related:
                related.add(item)
                pending.extend(links[item] - related)
        roots.update(dict.fromkeys(related, min(related)))
        if (any(len(by_url.get(item, ())) > 1 or len(tenants.get(item, ())) > 1
                for item in related) or len(set().union(*(units.get(k, set()) for k in related))) > 1):
            conflict.update(related)
    return roots, conflict


def identities(snapshot, jobs):
    entries = [(Job(**row["job"]), row) for row in snapshot["attempts"].values()]
    all_jobs = list(jobs) + [job for job, _ in entries]
    roots, conflict = groups(all_jobs, (row.get("aliases", ()) for _, row in entries))
    aliases, scopes = {}, {}
    for key, root in roots.items():
        aliases.setdefault(root, set()).add(key)
    for job in all_jobs:
        scopes.setdefault(roots[job.key], set()).add(job.tenant_key)
    for job, row in entries:
        scopes[roots[job.key]].update(row.get("scopes", ()))
    return entries, roots, conflict, aliases, scopes


def identity_facts(snapshot, jobs, selected):
    _, roots, conflict, aliases, scopes = identities(snapshot, jobs)
    if selected.key in conflict:
        raise ValueError("identity conflict")
    root = roots[selected.key]
    return dict(aliases=sorted(aliases[root]), scopes=sorted(scopes[root]))


def cooldown(snapshot, aliases, scopes):
    return max(snapshot["cooldowns"].get(key, 0) for key in {HOST, *aliases, *scopes})


def plan(snapshot, jobs, now):
    jobs = tuple(jobs)
    entries, roots, conflict, aliases, scopes = identities(snapshot, jobs)
    held, amounts, caps, waits = set(), {}, {}, {}
    busy, starts = False, []
    for previous, row in entries:
        state = row["state"]
        root = roots[previous.key]
        starts.append(row["at"])
        busy |= state in BUSY
        if state in HELD and not (state == "closed_absent" and row.get("new_requested") is True):
            held.add(root)
        if state in OCCUPIED and previous.quota_key:
            subject = previous.quota_key
            amounts.setdefault(subject, set()).add(root)
            caps[subject] = min(caps.get(subject, previous.quota), previous.quota)
        waits[root] = max(waits.get(root, 0), row.get("retry", 0))
    tomorrow = (now // DAY + 1) * DAY
    earliest = max(starts, default=-MIN_INTERVAL) + MIN_INTERVAL
    if sum(t >= tomorrow - DAY for t in starts) >= MAX_DAILY:
        earliest = max(earliest, tomorrow)
    choices, delayed, counters, wake = [], [], [], []
    selected, seen = set(), set()
    for job in sorted(jobs, key=rank):
        root, subject = roots[job.key], job.quota_key
        until = max(earliest, waits.get(root, 0), cooldown(snapshot, aliases[root], scopes[root]))
        if not job.detail or job.key in conflict:
            reason = "preview"
        elif root in held or root in seen:
            reason = "locked"
        elif job.due is not None and now > job.due:
            reason = "expired"
        elif subject and len(amounts.get(subject, ())) >= min(job.quota, caps.get(subject, job.quota)):
            reason = "quota"
        elif busy:
            reason = "busy"
        elif until > now:
            reason = "wait"
            wake.append(until)
        elif subject and subject in selected:
            reason = "standby"
        else:
            choices.append(job)
            selected.add(subject)
            seen.add(root)
            continue
        delayed.append((job.key, reason))
        counters.append(reason)
    return Plan(snapshot["version"], digest([asdict(job) for job in jobs]), tuple(choices),
                tuple(delayed), min(wake, default=None), tuple(counters))
