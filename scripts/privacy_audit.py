"""Offline review of an untrusted source snapshot. Run a trusted copy in isolated mode."""
import argparse
import ast
from collections import Counter
import hashlib
from html import unescape
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import token
import tokenize
import unicodedata
import urllib.parse
import warnings
import xml.etree.ElementTree as ET
import zlib

LIMIT = 1024 * 1024
MAX_PACKAGE = 12 * LIMIT
AUTHOR = "Apply Harness Contributors"
MAILBOX = "contributors@example.com"
HOST = "jobs.example.com"
PROFILE = {"name": "Alex Example", "email": "alex@example.com"}
JOBS = {"jobs": [{"unit": "Example " + c, "title": "Example Role " + c,
                  "url": "https://" + HOST + "/positions/demo-" + c.lower()}
                 for c in "ABC"]}
FILES = set("""
README.md README_ZH.md README.en.md LICENSE SECURITY.md CONTRIBUTING.md pyproject.toml
.gitignore .env.example .github/workflows/ci.yml docs/ARCHITECTURE.md
docs/ETHICS_AND_COMPLIANCE.md config/profile.example.yaml config/jobs.example.json
scripts/privacy_audit.py tests/test_showcase.py
docs/assets/python.svg docs/assets/privacy.svg docs/assets/license.svg
docs/assets/hero-banner.svg docs/assets/architecture.svg docs/assets/lifecycle-state.svg
docs/assets/adapter-matrix.svg docs/showcase/index.html docs/showcase/run.schema.json
""".split())
FILES.update("apply_harness/" + item + ".py" for item in
             "__init__ __main__ cli types scheduler policy ledger intent evidence prompt_builder".split())
FILES.update("apply_harness/adapters/" + item + ".py" for item in
             "__init__ browser runner notifier mock playwright_cdp generic_cli".split())
FILES.update("tests/test_" + item + ".py" for item in
             "policy scheduler ledger intent evidence adapters prompt_builder privacy_audit cli".split())


def require(condition):
    if not condition:
        raise ValueError()


def normal(value):
    value = unicodedata.normalize("NFKC", value)
    return "".join(c for c in value if unicodedata.category(c) != "Cf").casefold()


SLASH = re.escape(chr(92))
ESCAPE = re.compile(
    SLASH + r"u([dD][89aAbB][0-9a-fA-F]{2})" + SLASH + r"u([dD][c-fC-F][0-9a-fA-F]{2})"
    + "|" + SLASH + r"(?:U([0-9a-fA-F]{8})|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2}))"
    + "|" + SLASH + r"[uU](?!(?i:sers)(?:[/\\]|$))(?=[0-9a-fA-F]|\w{4})")


def decoded(match):
    high, low, wide, short, byte = match.groups()
    if high:
        return chr(0x10000 + ((int(high, 16) - 0xD800) << 10) + int(low, 16) - 0xDC00)
    digits = wide or short or byte
    require(digits)
    point = int(digits, 16)
    require(point <= 0x10FFFF and not 0xD800 <= point <= 0xDFFF)
    return chr(point)


def views(raw):
    yield raw
    value = raw
    for _ in range(4):
        # Keep the escape introducer's case until the code point is decoded.
        value = unicodedata.normalize("NFKC", value)
        value = "".join(c for c in value if unicodedata.category(c) != "Cf")
        yield normal(value).replace("\\", "/")
        new = urllib.parse.unquote(value.replace("\\/", "/").replace("\\\\", "\\"))
        new = ESCAPE.sub(decoded, new)
        if new == value:
            return
        value = new
    require(False)


def entropy(value):
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def high_entropy(value):
    for token in re.findall(r"[A-Za-z0-9+/_=-]{24,}", value):
        if re.fullmatch(r"[a-fA-F0-9]{32,}", token):
            if entropy(token.lower()) >= 3.5:
                return True
        elif entropy(token) >= 4.3:
            return True
    return False


PATH = r"(?:[a-z]:)?/+(?:users|volumes|home|private|var|opt|mnt|tmp|root|etc)/|[~]/|[/]{2}[^\s/]+/(?:users|share)/"
CONTACT = (r"(?<!\w)\+?(?:\d[ ()-]*){10,17}[\dx](?!\w)|"
           r"(?<!\w)\d{4}[-/.]\d\d?[-/.]\d\d?(?!\w)|"
           r"(?:student[_ -]?id|phone|salary|school|degree|city|employer|real_name|address|"
           r"university|compensation|offer|job[_ -]?id)[\"']?\s*[:=]\s*[\"']?[\w+]|"
           r"(?:联系电[话]|电[话]|手[机]|联系方[式])[\"']?\s*[:=：]?\s*[\"']?"
           r"(?<!\d)(?![a-f0-9]{16}(?!\w)(?<!\d{16}))\+?(?:\d[ ()-]*){10,17}\d(?!\d)|"
           r"(?:姓[名]|手[机]|身[份]证|学[历]|薪[资]|院[校]|住[址]|录[取]|求职意[向]|申请单[位]|聘用单[位]|意向城[市])"
           r"[\"']?\s*[:=：]")
KEY = (r"(?:sk-|aiza|ghp_|xoxb-|github_pat_|akia)[a-z0-9_-]{8,}|"
       r"\beyj[\w-]{4,}\.[\w-]{4,}\.[\w-]{5,}|-{4,}begin [a-z0-9 ]*private key|"
       r"(?:authorization|api[_-]?key|password|sessionid|private[_-]?key|secret(?:[_-]?key)?|"
       r"access[_-]?token|token|cookies?|csrf[_-]?token|storage_state|"
       r"proxy(?:[_-]?port)?|smtp[_-]?(?:host|server))[\"']?\s*[:=]\s*[\"']?[\w+/.\[{-]+|"
       r"\bbearer\s+[a-z0-9._-]{6,}")
IP = (r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])|localhost:\d+|"
      r"\[?[a-f0-9]*::[a-f0-9:]+\]?:\d+|\[(?:[a-f0-9]*:){2,}[a-f0-9:]+\]")
EMAIL = re.compile(r"[\w.+%-]+@[\w.-]+\.[\w-]+")
URL = re.compile(r"(?i)(?:[a-z][\w+-]*:)?[/]{2}[^\s\"'<>)]+" )
DOMAIN = re.compile(r"(?<![\w.-])(?:[\w-]+\.)+(?:com|net|org|edu|gov|co|cn|dev|ai|io|"
                    r"us|ca|uk|de|fr|jp|au|ru|me|info|jobs|work|app|xyz|tech|site|online|"
                    r"test|invalid|local|example|cloud|top|biz|pro|cc|careers|hr|live|"
                    r"company|solutions|space|store|network|world|link|website|"
                    r"xn--[\w-]+|[^\x00-\x7f]{2,})(?![\w.-])")
RULES = [(code, re.compile(pattern, re.I)) for code, pattern in
         (("P01", PATH), ("P02", CONTACT), ("P03", KEY), ("P04", IP))]


# Match unknown suffixes in prose and configuration as well as standalone hosts.
INLINE = re.compile(r"(?<![\w.-])(?:[^\W_](?:[^\W_]|-)*\.)+(?:[^\W\d_]{2,}|xn--[\w-]+)(?![\w-]|\.\w)")
FILE_TYPES = {"md", "svg", "html", "py", "txt", "example", "json", "yml", "yaml", "toml", "log", "lock", "gz"}
CODE_NAMES = {"json.loads", "profile.name", "profile.email", "json.dumps", "os.path.join", "modelrunner.propose",
              "matrix.python", "matrix.mask", "tool.setuptools", "core.fsmonitor", "os.exec",
              "os.fork", "os.spawn", "os.system", "socket.socket", "subprocess.popen",
              "tempfile.temporarydirectory", "record.receipt", "job.title", "job.unit", "job.url"}


def python_text(text):
    """Map literal and comment token fragments to physical lines, or scan all on error."""
    fragments = {}
    try:
        # Tokenization alone accepts some invalid programs. Parse without executing
        # the input and keep syntax warnings from echoing source on stderr.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ast.parse(text)
            for item in tokenize.generate_tokens(io.StringIO(text).readline):
                kind = token.tok_name[item.type]
                if kind == "ERRORTOKEN":
                    return None
                if kind not in {"STRING", "COMMENT", "FSTRING_MIDDLE", "TSTRING_MIDDLE"}:
                    continue
                pieces = [item.string]
                if kind == "STRING" and item.string[:2].lower().startswith(("f", "rf")):
                    # Before Python 3.12, f-string expressions share the string token.
                    node = ast.parse(item.string, mode="eval").body
                    pieces = [part.value for part in ast.walk(node)
                              if isinstance(part, ast.Constant) and isinstance(part.value, str)]
                for piece in pieces:
                    for number, part in enumerate(piece.split("\n"), item.start[0]):
                        fragments.setdefault(number, []).append(part)
    except (SyntaxError, tokenize.TokenError, ValueError, RecursionError, OverflowError):
        return None
    return fragments


# Exact uses in embedded Python probes. No standalone host is exempted here.
PROBE_EXPRESSIONS = ("event.startswith(", "attempted.append(", "sys.addaudithook(",
                     "sys.path.insert(", "sys.argv[", "store.read(", "service.tick(",
                     "service.calls == 0")


def inline_domains(value, *, fragment=False):
    # An ideographic full stop also separates normal sentences. Convert it in
    # delimited host tokens, keeping prose punctuation outside those tokens.
    value = re.sub(r"(^|[\s:=\"'/])([\w.-]+)[。｡]([\w.-]+)(?=[。｡\s\"'/]|$)",
                   lambda m: m[1] + m[2] + "." + m[3], value.replace("．", "."))
    for match in INLINE.finditer(value):
        before = value[:match.start()]
        if fragment and value.lower().startswith(PROBE_EXPRESSIONS, match.start()):
            continue
        host = match[0].encode("idna").decode("ascii").lower()
        if host.rsplit(".", 1)[-1] in FILE_TYPES or host in CODE_NAMES:
            continue
        if host == HOST or (host == HOST.split(".", 1)[1] and
                            before.endswith(("alex@", "contributors@"))):
            continue
        return True
    return False


# Recognize exact member expressions only in the inline script, outside literals.
# Other rules, including URLs, contacts, keys and private terms, still see the full line.
SCRIPT_API = {
    "Array": "from isArray",
    "JSON": "parse stringify",
    "Math": "ceil",
    "Object": "entries hasOwn keys",
    "body": "append insertRow replaceChildren",
    "button": "onclick setAttribute",
    "buttons": "forEach",
    "document": "createElement documentElement getElementById querySelector",
    "drop": "classList:add classList:remove ondragleave ondragover",
    "empty": "append",
    "entries": "length slice",
    "event": "dataTransfer:files preventDefault target:files target:value",
    "files": "length",
    "metrics": "append replaceChildren",
    "node": "append className textContent",
    "root": "dataset:theme",
    "row": "append id platform replaceChildren state",
    "rows": "findIndex length",
    "scenario": "action after fixed guarded result tip",
    "shown": "length",
    "steps": "forEach",
    "tile": "append",
    "tr": "append",
    "window": "ondragover ondrop",
}
JS_MEMBERS = {(base + "." + suffix.replace(":", ".")).casefold()
              for base, names in SCRIPT_API.items() for suffix in names.split()}


def script_line(value):
    parts = re.split(r"""("[^"]*"|'[^']*'|`[^`]*`|[/]{2}.*$)""", value)
    for index in range(0, len(parts), 2):
        parts[index] = INLINE.sub(lambda m: " " if m[0].casefold() in JS_MEMBERS else m[0],
                                  parts[index])
    return "".join(parts)


SVG_NS = "http:" + "/" * 2 + "www" + "." + "w3" + "." + "org/2000/svg"
SVG_TAGS = set("svg title desc defs g linearGradient stop rect circle ellipse path text".split())
SVG_ATTRS = set("""
viewBox width height role id x1 y1 x2 y2 offset stop-color stop-opacity x y rx ry
fill stroke font-family font-weight font-size text-anchor transform cx cy r d
stroke-width stroke-linecap stroke-linejoin
""".split())


def static_svg(data):
    if any(marker in data for marker in (b"<!", b"<?", b"&")):
        return False
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return False
    prefix = "{" + SVG_NS + "}"
    if root.tag != prefix + "svg":
        return False
    for node in root.iter():
        if not node.tag.startswith(prefix) or node.tag[len(prefix):] not in SVG_TAGS:
            return False
        if set(node.attrib) - SVG_ATTRS:
            return False
        for key in ("fill", "stroke", "stop-color"):
            if key in node.attrib and not re.fullmatch(
                    r"none|#(?:[A-Fa-f0-9]{3}){1,2}|url\(#[a-zA-Z0-9_-]+\)", node.attrib[key]):
                return False
    return True


def bad_source(value, *, python=False, script=False):
    # Retain standalone host detection even when a bare line parses as an attribute.
    if (not python or INLINE.fullmatch(value.strip())) and inline_domains(
            script_line(value) if script else value):
        return True
    if re.search(r"(?i)\bjobs\.example\.com\.[\w-]+", value):
        return True
    if not python and re.search(r"(?i)^\s*(?:name|tel)\s*[:=]\s*[\w+]", value):
        return True
    if any(m[0] not in (MAILBOX, PROFILE["email"]) for m in EMAIL.finditer(value)):
        return True
    for match in URL.finditer(value):
        target = match[0]
        if target.startswith("//") and not re.match(r"[/]{2}[\w.\[]", target):
            continue
        if target not in {job["url"] for job in JOBS["jobs"]}:
            return True
    for match in DOMAIN.finditer(value):
        host = match[0].encode("idna").decode("ascii").lower()
        if python and host == "os." + "link" and value[match.end():].startswith("("):
            continue
        if host == HOST and value[match.end():].startswith(("/", "?", "#", ":")):
            if not value[:match.start()].endswith("https://"):
                return True
        if host != HOST and not (host == HOST.split(".", 1)[1] and
                                 value[:match.start()].endswith(("alex@", "contributors@"))):
            return True
    return False


def read_file(path, *, limit=LIMIT, private=False):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= limit)
    require(before.st_mode & 0o400)
    if private:
        require(before.st_uid == os.getuid() and stat.S_IMODE(before.st_mode) == 0o600)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        require(os.path.samestat(before, os.fstat(fd)))
        data = handle.read(limit + 1)
        after = path.lstat()
        require(os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns)
        require(len(data) == before.st_size)
        return data


def no_duplicates(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def canonical_tar(files):
    """The release format is sorted, plain USTAR with neutral metadata."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, content in sorted(files.items()):
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o644
            archive.addfile(member, io.BytesIO(content))
    return output.getvalue()


class Audit:
    def __init__(self, repo):
        self.root = repo.resolve(strict=True)
        self.count = self.hits = 0
        self.words = set()
        self.local_words = None
        self.checked = set()
        self.fingerprint = hashlib.sha256()
        require(Path(self.git("rev-parse", "--show-toplevel").decode().strip()) == self.root)

    def git(self, *args, data=None):
        env = dict(PATH=os.environ["PATH"], GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                   GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
                   GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        return subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(self.root), *args],
                              env=env, input=data, stdout=subprocess.PIPE, timeout=30,
                              stderr=subprocess.DEVNULL, check=True).stdout

    def load_words(self, release):
        value = os.environ.get("APPLY_AUDIT_WORDS", "")
        filename = os.environ.get("APPLY_AUDIT_WORDS_FILE")
        if filename:
            path = Path(filename)
            require(not path.is_symlink())
            path = path.resolve(strict=True)
            if self.root in path.parents:
                require(path == self.root / ".privacy.local")
                require(self.git("check-ignore", "--", path.name))
                require(not self.git("ls-files", "--", path.name))
                require(not self.git("log", "--all", "--format=%H", "--", path.name))
                self.local_words = path
            value += "\n" + read_file(path, private=True).decode()
        self.words = {normal(line.strip()) for line in value.splitlines() if line.strip()}
        require(not release or any(self.words))

    def hit(self, rule, source, number=0):
        self.hits += 1
        if self.hits <= 40:
            print(rule, source, self.count, number)

    def record(self, data):
        self.fingerprint.update(hashlib.sha256(data).digest())

    def scan(self, data, source, *, python=False, svg=False, html=False):
        self.record(data)
        require(len(data) <= LIMIT and b"\0" not in data)
        text = data.decode("utf-8")
        require(all(c in "\n\r\t" or ord(c) >= 32 for c in text))
        self.count += 1
        if (data, python, svg, html) in self.checked:
            return
        self.checked.add((data, python, svg, html))
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        fragments = python_text(text) if python else None
        script = False
        for number, line in enumerate(text.split("\n"), 1):
            if html and line.strip() in {"<script>", "</script>"}:
                script = line.strip() == "<script>"
            alerts = set()
            if fragments is not None and any(
                    inline_domains(view, fragment=True)
                    for part in fragments.get(number, ()) for view in views(part)):
                alerts.add("P05")
            variants = set(views(line))
            if html and "&" in line:
                variants.update(views(unescape(line)))
            for value in variants:
                if any(word in normal(value) for word in self.words):
                    alerts.add("P00")
                alerts.update(code for code, pattern in RULES if pattern.search(value))
                check = value.replace('xmlns="' + SVG_NS + '"', "") if svg else value
                if bad_source(check, python=fragments is not None, script=script):
                    alerts.add("P05")
                if high_entropy(value):
                    alerts.add("P06")
            for rule in sorted(alerts):
                self.hit(rule, source, number)

    def entry(self, name, data, source):
        self.scan(name.encode(), source)
        if name == ".privacy.local":
            require(self.local_words is None)
            self.hit("P07", source)
        if name.lower().endswith((".pdf", ".jpeg", ".jpg", ".gif", ".png", ".zip", ".gz",
                                  ".tar", ".webp", ".bin", ".heic", ".bmp", ".mp4")):
            self.hit("P08", source)
        if name in {"config/profile.example.yaml", "config/jobs.example.json"}:
            expected = JOBS if name.endswith(".json") else PROFILE
            if json.loads(data, object_pairs_hook=no_duplicates) != expected:
                self.hit("P09", source)
        svg = name.lower().endswith(".svg")
        if svg and not static_svg(data):
            self.hit("P08", source)
        self.scan(data, source, python=name.endswith(".py"), svg=svg,
                  html=name.lower().endswith(".html"))

    def worktree(self):
        files = {}

        def walk(directory):
            for path in sorted(directory.iterdir()):
                if path == self.root / ".git" or path == self.local_words:
                    continue
                name = path.relative_to(self.root).as_posix()
                require(not path.is_symlink())
                if path.is_dir():
                    self.scan(name.encode(), "worktree")
                    walk(path)
                else:
                    files[name] = read_file(path)
                    self.entry(name, files[name], "worktree")

        walk(self.root)
        return files

    def objects(self, ids):
        keys = sorted(set(ids))
        if not keys:
            return {}
        query = b"".join(oid + b"\n" for oid in keys)
        headers = self.git("cat-file", "--batch-check", data=query).splitlines()
        require(len(headers) == len(keys))
        sizes = []
        for oid, header in zip(keys, headers):
            key, kind, length = header.split()
            require(key == oid and kind in {b"blob", b"tree", b"tag", b"commit"})
            sizes.append(int(length))
        require(max(sizes) <= LIMIT and sum(sizes) <= MAX_PACKAGE * 4)
        stream = io.BytesIO(self.git("cat-file", "--batch", data=query))
        result = {}
        for key, header, size in zip(keys, headers, sizes):
            require(stream.readline() == header + b"\n")
            content = stream.read(size)
            require(len(content) == size and stream.read(1) == b"\n")
            result[key] = header.split()[1], content
        require(not stream.read())
        return result

    def index(self):
        entries = {}
        raw = self.git("ls-files", "--stage", "-z")
        self.record(raw)
        for row in raw.split(b"\0")[:-1]:
            meta, name = row.split(b"\t", 1)
            mode, oid, stage = meta.split()
            require(stage == b"0" and mode == b"100644")
            entries[name.decode()] = oid
        objects = self.objects(entries.values())
        files = {}
        for name, oid in entries.items():
            kind, contents = objects[oid]
            require(kind == b"blob")
            self.entry(name, contents, "index")
            files[name] = contents
        return files

    def identity(self, raw, tag):
        header, sep, body = raw.partition(b"\n\n")
        require(sep)
        required = [b"tagger"] if tag else [b"author", b"committer"]
        for key in required:
            values = [row for row in header.splitlines() if row.startswith(key + b" ")]
            expected = key + b" " + AUTHOR.encode() + b" <" + MAILBOX.encode() + b"> "
            if len(values) != 1 or not values[0].startswith(expected) or not re.fullmatch(
                    rb"\d+ \+0000", values[0][len(expected):]):
                self.hit("G01", "history")
        self.scan(body, "history")
        for row in header.splitlines():
            field = row.partition(b" ")[0]
            if field in required:
                self.scan(row.rsplit(b" ", 2)[0], "history")
            elif field == b"tag":
                self.scan(row, "history")
            elif field not in ({b"object", b"type"} if tag else {b"tree", b"parent"}):
                self.hit("G02", "history")

    def history(self, *, release=False):
        require(self.git("rev-parse", "--is-shallow-repository").strip() == b"false")
        for special in ("info/grafts", "objects/info/alternates"):
            location = self.git("rev-parse", "--git-path", special).decode().strip()
            require(not (self.root / location).exists())
        head = self.git("rev-parse", "--verify", "HEAD").strip()
        refs = self.git("for-each-ref", "--format=%(objectname) %(refname)")
        if self.git("branch", "--no-merged", "HEAD", "--format=%(refname)").strip():
            self.hit("G03", "ref")
        self.record(head)
        self.record(refs)
        ids = {head}
        for row in refs.splitlines():
            oid, name = row.split(b" ", 1)
            require(not name.startswith(b"refs/replace/"))
            ids.add(oid)
            self.scan(name, "ref")
        rows = self.git("rev-list", "--objects", "--all", "HEAD").splitlines()
        ids.update(row.split(b" ", 1)[0] for row in rows)
        objects = self.objects(ids)
        logged = self.git("log", "--all", "HEAD", "--no-use-mailmap", "--no-show-signature",
                          "--format=%H", "--").splitlines()
        require(set(logged) == {key for key, (kind, _) in objects.items() if kind == b"commit"})
        require(head in logged)
        if release and (logged != [head] or b"\nparent " in objects[head][1].partition(b"\n\n")[0]):
            self.hit("G04", "history")
        files = {}
        named = set()
        for oid, (kind, raw) in objects.items():
            self.record(oid)
            if kind == b"tree":
                for row in self.git("ls-tree", "-z", oid.decode()).split(b"\0")[:-1]:
                    meta, name = row.split(b"\t", 1)
                    mode, child_kind, child = meta.split()
                    require(child in objects and objects[child][0] == child_kind)
                    require(mode in (b"100644", b"040000"))
                    self.scan(name, "history")
                    if name == b".privacy.local":
                        require(self.local_words is None)
                        self.hit("P07", "history")
            elif kind in {b"commit", b"tag"}:
                self.identity(raw, kind == b"tag")
                if kind == b"commit":
                    for row in self.git("ls-tree", "-rz", oid.decode()).split(b"\0")[:-1]:
                        meta, name = row.split(b"\t", 1)
                        mode, child_kind, child = meta.split()
                        require(mode == b"100644" and child_kind == b"blob")
                        named.add(child)
                        content = objects[child][1]
                        self.entry(name.decode(), content, "history")
                        if oid == head:
                            files[name.decode()] = content
        for key, (kind, raw) in objects.items():
            if kind == b"blob" and key not in named:
                self.scan(raw, "history")
        return files

    def package(self, artifact, files):
        require(artifact is not None and self.root not in artifact.resolve().parents)
        data = read_file(artifact, limit=MAX_PACKAGE)
        self.record(data)
        stream = zlib.decompressobj(31)
        raw = stream.decompress(data, MAX_PACKAGE + 1)
        require(len(raw) <= MAX_PACKAGE and stream.eof)
        if (stream.unused_data or data[3:8] != bytes(5) or
                raw != canonical_tar(files) or set(files) != FILES):
            self.hit("A01", "package")
        seen = set()
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            for member in archive:
                name = member.name
                self.scan(name.encode(), "package")
                if (name in seen or name not in FILES or member.type != tarfile.REGTYPE or
                        member.pax_headers or member.size > LIMIT):
                    self.hit("A02", "package")
                    continue
                seen.add(name)
                with archive.extractfile(member) as handle:
                    content = handle.read()
                self.entry(name, content, "package")
                if content != files.get(name):
                    self.hit("A03", "package")
        if seen != FILES:
            self.hit("A04", "package")

    def run(self, args):
        self.load_words(args.release)
        if args.worktree or args.release:
            work = self.worktree()
        if args.index or args.release:
            index = self.index()
        if args.history or args.release:
            files = self.history(release=args.release)
        if args.release:
            if work != index or index != files:
                self.hit("A05", "snapshot")
            self.package(args.artifact, files)
        return self.fingerprint.digest()


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError()


def main(argv=None):
    try:
        parser = Parser(add_help=False, allow_abbrev=False)
        for option in ("worktree", "index", "history", "release"):
            parser.add_argument("--" + option, action="store_true")
        parser.add_argument("--repo", type=Path, default=Path.cwd())
        parser.add_argument("--artifact", type=Path)
        if argv is None:
            argv = sys.argv[1:]
        args = parser.parse_args(argv or ["--worktree", "--index", "--history"])
        require(args.release or args.worktree or args.index or args.history)
        require(args.release == bool(args.artifact))
        audit = Audit(args.repo)
        signature = audit.run(args)
        if args.release:
            repeat = Audit(args.repo)
            require(signature == repeat.run(args) and repeat.hits == audit.hits)
        print("S00", "total", audit.count, audit.hits)
        return int(bool(audit.hits))
    except Exception:
        print("E02", "incomplete", 1)
        return 2


if __name__ == "__main__":
    sys.exit(main())
