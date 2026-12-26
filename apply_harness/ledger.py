"""One POSIX writer, durable snapshots, and immutable per-attempt artifacts."""
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import fcntl
import os
from pathlib import Path
import re
import secrets
import stat

from .policy import BUSY, DAY, cooldown, identity_facts, plan
from .types import Job, digest, encode, strict_json

LIMIT = 4 * 1024 * 1024
STATES = BUSY | {"unconfirmed", "confirmed", "prior", "handoff", "closed_absent",
                 "deferred", "quarantined", "stalled", "released"}


class UnsafeStore(RuntimeError):
    """Storage cannot prove the safety of a write or a new reservation."""


def ensure(ok):
    if not ok:
        raise UnsafeStore("invalid private state")


def private_dir(path, create=False):
    path = Path(path).absolute()
    source = Path(__file__).resolve().parents[1]
    ensure(path == path.resolve() and ".." not in path.parts)
    ensure(path != source and source not in path.parents)
    if create and not path.exists():
        try:
            path.mkdir(mode=0o700)
            sync_dir(path.parent)
        except FileExistsError:
            pass
    before = path.lstat()
    ensure(stat.S_ISDIR(before.st_mode) and stat.S_IMODE(before.st_mode) == 0o700)
    ensure(before.st_uid == os.getuid())
    return path


def sync_dir(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def child(root, name):
    ensure(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", name))
    return private_dir(root) / name


def inspect_file(info):
    ensure(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid())
    ensure(info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= LIMIT)


def read_private(root, name):
    path = child(root, name)
    before = path.lstat()
    inspect_file(before)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        inspect_file(info)
        ensure(os.path.samestat(before, info))
        data = stream.read(LIMIT + 1)
        ensure(len(data) == info.st_size and os.path.samestat(path.lstat(), info))
        return data


def write_private(root, name, data, *, replace=False):
    ensure(type(data) is bytes and len(data) <= LIMIT)
    path = child(root, name)
    if replace:
        ensure(name == "ledger.json")
        inspect_file(path.lstat())
    temp = child(root, "stage-" + secrets.token_hex(12))
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(fd, 0o600)
            ensure(stream.write(data) == len(data))
            stream.flush()
            os.fsync(fd)
        if replace:
            os.replace(temp, path)
        else:
            os.link(temp, path, follow_symlinks=False)
            temp.unlink()
        sync_dir(root)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def exclusive(root, name, *, nonblocking=False):
    path = child(root, name)
    info = path.lstat()
    inspect_file(info)
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
        inspect_file(os.fstat(fd))
        ensure(os.path.samestat(path.lstat(), os.fstat(fd)) and os.path.samestat(info, os.fstat(fd)))
        yield
    finally:
        os.close(fd)


def identity(job, record):
    # Earlier rows carry only the selected job's own strong keys.
    keys = record.get("aliases", sorted(job.aliases))
    scopes = record.get("scopes", [job.tenant_key])
    for group in (keys, scopes):
        ensure(isinstance(group, list) and group == sorted(set(group)))
        ensure(all(re.fullmatch(r"[a-f0-9]{64}", key) for key in group))
    ensure(job.aliases.issubset(keys) and job.tenant_key in scopes)
    return dict(aliases=keys, scopes=scopes)


def validate(state):
    ensure(set(state) == {"schema", "version", "attempts", "metrics", "cooldowns"})
    ensure(type(state["schema"]) is int and state["schema"] == 1)
    ensure(type(state["version"]) is int and state["version"] >= 0)
    for key in ("metrics", "cooldowns"):
        ensure(type(state[key]) is dict)
        ensure(all(type(value) is int and value >= 0 for value in state[key].values()))
    ensure(type(state["attempts"]) is dict)
    for handle, row in state["attempts"].items():
        ensure(re.fullmatch(r"[a-f0-9]{32}", handle) and row["state"] in STATES)
        ensure(type(row["at"]) is int and row["at"] >= 0)
        job = Job(**row["job"])
        ensure(job.key == row["key"])
        identity(job, row)
        if row["state"] in {"armed", "verifying", "confirmed"}:
            ensure(row["approval"] and row["check"])
        if row["state"] == "confirmed":
            ensure(row["receipt"])
        if row["state"] == "handoff":
            ensure(row["wall"] in {"login", "captcha", "challenge"} and "draft" in row)


class Ledger:
    def __init__(self, root):
        try:
            self.root = private_dir(root, create=True)
            if not any(self.root.iterdir()):
                try:
                    write_private(self.root, "ledger.lock", b"")
                except FileExistsError:
                    pass
                else:
                    with exclusive(self.root, "ledger.lock"):
                        write_private(self.root, "executor.lock", b"")
                        state = dict(schema=1, version=0, attempts={}, metrics={}, cooldowns={})
                        self._save(state, new=True)
            self.read()
            inspect_file((self.root / "executor.lock").lstat())
        except (OSError, ValueError, TypeError) as exc:
            raise UnsafeStore("storage unavailable") from exc

    def _load(self):
        try:
            raw = strict_json(read_private(self.root, "ledger.json"))
            state = raw["state"]
            ensure(set(raw) == {"state", "digest"} and raw["digest"] == digest(state))
            validate(state)
            return state
        except (OSError, TypeError, KeyError, ValueError, AttributeError) as exc:
            raise UnsafeStore("snapshot unreadable") from exc

    def _save(self, state, *, new=False):
        validate(state)
        if not new:
            state["version"] += 1
        content = encode({"state": state, "digest": digest(state)})
        write_private(self.root, "ledger.json", content, replace=not new)

    @contextmanager
    def locked(self):
        with exclusive(self.root, "ledger.lock"):
            yield self._load()

    def executor(self):
        return exclusive(self.root, "executor.lock", nonblocking=True)

    def read(self):
        with self.locked() as state:
            return state

    def folder(self, handle, create=False):
        ensure(re.fullmatch(r"[a-f0-9]{32}", handle))
        return private_dir(child(self.root, handle), create=create)

    def claim(self, proposed, jobs, now):
        jobs = tuple(jobs)
        with self.locked() as state:
            self._inspect_attempts(state)
            current = plan(state, jobs, now)
            if not current.choices or current != proposed:
                return None
            job = current.choices[0]
            handle = secrets.token_hex(16)
            ensure(handle not in state["attempts"] and not child(self.root, handle).exists())
            facts = identity_facts(state, jobs, job)
            state["attempts"][handle] = dict(job=asdict(job), key=job.key, at=now,
                                              state="reserved", **facts)
            for event in current.events:
                state["metrics"][event] = state["metrics"].get(event, 0) + 1
            self._save(state)
            return handle

    def _inspect_attempts(self, state):
        """Unknown intent directories block all new actions until reconciled."""
        for path in self.root.iterdir():
            if path.name in {"ledger.lock", "ledger.json", "executor.lock"}:
                inspect_file(path.lstat())
            elif path.name.startswith("stage-"):
                inspect_file(path.lstat())
            else:
                ensure(path.name in state["attempts"])
                directory = self.folder(path.name)
                for entry in directory.iterdir():
                    inspect_file(entry.lstat())
                    if entry.name == "submit_intent.json":
                        ensure(state["attempts"][path.name]["state"] in
                               {"armed", "verifying", "unconfirmed", "closed_absent", "confirmed"})

    def recover(self, now):
        """An orphan with a complete identity gets a permanent read-only hold."""
        with self.executor(), self.locked() as state:
            changed = []
            for path in self.root.iterdir():
                if not re.fullmatch(r"[a-f0-9]{32}", path.name):
                    continue
                handle = path.name
                folder = self.folder(handle)
                intent = folder / "submit_intent.json"
                if intent.exists() or intent.is_symlink():
                    try:
                        data = strict_json(read_private(folder, intent.name))
                        ensure(data["schema"] == 1 and data["key"] and data["job"] and data["attempt"])
                    except (KeyError, TypeError, ValueError) as exc:
                        raise UnsafeStore("invalid intent") from exc
                    ensure(data["attempt"] == handle)
                    job = Job(**data["job"])
                    ensure(data["key"] == job.key)
                    facts = identity(job, data)
                    if handle not in state["attempts"]:
                        state["attempts"][handle] = dict(job=asdict(job), key=job.key, at=now,
                                                        state="unconfirmed", orphan=True, **facts)
                        changed.append(handle)
                    row = state["attempts"][handle]
                    ensure(row["key"] == job.key and identity(job, row) == facts)
                    if row["state"] not in {"confirmed", "unconfirmed", "closed_absent"}:
                        row["state"] = "unconfirmed"
                        changed.append(handle)
            for handle, row in state["attempts"].items():
                if row["state"] in {"armed", "verifying"}:
                    row["state"] = "unconfirmed"
                    changed.append(handle)
            self._inspect_attempts(state)
            if changed:
                self._save(state)
            return tuple(changed)

    def defer_until(self, scope_key, until):
        ensure(type(until) is int and until >= 0)
        with self.locked() as state:
            state["cooldowns"][scope_key] = max(until, state["cooldowns"].get(scope_key, 0))
            self._save(state)

    def arm(self, state, version, handle, check, approval, now):
        """Called under the writer lock, before publishing an immutable intent."""
        row = state["attempts"][handle]
        self._inspect_attempts(state)
        job = Job(**row["job"])
        if (version != state["version"] or row["state"] != "review" or check.key != row["key"]
                or check.verdict != "PASS" or approval.accepted is not True or approval.ref != check.ref
                or not check.issued <= approval.at <= now <= check.expires
                or check.attempt != handle or approval.attempt != handle
                or (job.due is not None and now > job.due)
                or cooldown(state, **identity(job, row)) > now
                or any(other.get("approval") == check.ref for other in state["attempts"].values())):
            return False
        row.update(state="armed", check=asdict(check), approval=check.ref, approved_at=approval.at)
        self._save(state)
        return True

    def mark_verifying(self, handle, now, armed_version):
        with self.locked() as state:
            row = state["attempts"][handle]
            if row["state"] != "armed":
                return None
            if state["version"] != armed_version:
                row["state"] = "unconfirmed"
                self._save(state)
                return None
            row.update(state="verifying", action_at=now)
            self._save(state)
            return state["version"]

    @staticmethod
    def allow_action(state, version, check, now):
        """Called only under the writer lock by the live grant owner."""
        row = state["attempts"].get(check.attempt)
        if (not row or state["version"] != version or row["state"] != "verifying"
                or row["key"] != check.key or row["approval"] != check.ref
                or row["check"] != asdict(check) or check.verdict != "PASS"
                or not max(row["approved_at"], row["action_at"]) <= now <= check.expires):
            return False
        job = Job(**row["job"])
        return ((job.due is None or now <= job.due)
                and cooldown(state, **identity(job, row)) <= now)

    def record(self, handle, proof, now):
        return self._record(handle, proof, now, absent=False)

    def close_absent(self, handle, proof, now, *, owner, exited, in_flight):
        if owner is not True or exited is not True or in_flight is not False:
            return False
        with self.executor():
            return self._record(handle, proof, now, absent=True)

    def _record(self, handle, proof, now, *, absent):
        from .evidence import verify

        with self.locked() as state:
            row = state["attempts"][handle]
            if row["state"] not in ({"unconfirmed"} if absent else {"unconfirmed", "verifying"}):
                return False
            if row.get("orphan") or "check" not in row:
                return False
            folder = self.folder(handle)
            intent = strict_json(read_private(folder, "submit_intent.json"))
            ensure(intent["check_digest"] == digest(row["check"]) and intent["attempt"] == handle)
            intent["at"] = max(intent["at"], row.get("action_at", 0))
            valid = verify(proof, intent, row["check"], now, absent=absent)
            if valid:
                filename = "proof-" + proof.checksum
                try:
                    write_private(folder, filename, proof.raw)
                except FileExistsError:
                    ensure(hashlib.sha256(read_private(folder, filename)).hexdigest() == proof.checksum)
                row.update(state="closed_absent" if absent else "confirmed", receipt=proof.checksum,
                           reviewed_absence=absent)
            elif row["state"] == "verifying":
                row["state"] = "unconfirmed"
            else:
                return False
            self._save(state)
            return valid

    def request_new(self, handle, *, owner):
        """Keep the reviewed absence fact. A fresh attempt needs a new approval."""
        if owner is not True:
            return False
        with self.executor(), self.locked() as state:
            self._inspect_attempts(state)
            row = state["attempts"][handle]
            if row["state"] != "closed_absent" or row.get("new_requested"):
                return False
            proof = read_private(self.folder(handle), "proof-" + row["receipt"])
            ensure(row["reviewed_absence"] and hashlib.sha256(proof).hexdigest() == row["receipt"])
            row["new_requested"] = True
            self._save(state)
            return True

    def revise(self, handle):
        return self._move(handle, {"review"}, "filling")

    def begin(self, handle):
        return self._move(handle, {"reserved"}, "filling")

    def stall(self, handle):
        return self._move(handle, {"filling"}, "stalled")

    def review(self, handle):
        return self._move(handle, {"filling"}, "review")

    def _move(self, handle, expected, target, **facts):
        with self.locked() as state:
            row = state["attempts"][handle]
            if row["state"] not in expected:
                return False
            row.update(state=target, **facts)
            self._save(state)
            return True

    def park(self, handle, wall, fields):
        ensure(wall in {"login", "captcha", "challenge"})
        with self.locked() as state:
            row = state["attempts"][handle]
            if row["state"] not in {"filling", "review"}:
                return False
            self._inspect_attempts(state)
            try:
                ref = "draft.json"
                write_private(self.folder(handle, True), ref,
                              encode({"fields": [f for f in fields if f in {"full_name", "email"}]}))
            except (OSError, UnsafeStore):
                ref = None
            row.update(state="handoff", wall=wall, draft=ref)
            self._save(state)
            return True

    def fail(self, handle, now, *, collection=False):
        with self.locked() as state:
            row = state["attempts"][handle]
            if row["state"] != "filling":
                return False
            self._inspect_attempts(state)
            aliases = Job(**row["job"]).aliases
            recent = sum(1 for past in state["attempts"].values()
                         if past.get("collection") is collection and now - DAY < past["failure"] <= now
                         and aliases & Job(**past["job"]).aliases)
            quarantine = recent >= 2
            row.update(state="quarantined" if quarantine else "deferred", collection=collection,
                       failure=now, retry=now + (DAY if quarantine else 60 * (2 ** recent)))
            self._save(state)
            return True

    def resume(self, handle, *, owner, exited, checked, prior=False):
        """Manual handoff or stale reservation recovery requires a fresh review."""
        if owner is not True or exited is not True or checked is not True:
            return False
        with self.executor(), self.locked() as state:
            self._inspect_attempts(state)
            row = state["attempts"][handle]
            if row["state"] not in {"reserved", "filling", "review", "handoff", "stalled"}:
                return False
            row.update(state="prior" if prior else "released", reviewed=True)
            self._save(state)
            return True
