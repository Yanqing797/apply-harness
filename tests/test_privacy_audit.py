import io
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tarfile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "privacy_audit.py"
AUTHOR = "Apply Harness Contributors"
MAIL = "contributors@example.com"
BAIT = "synthetic" + "-marker"


def git(repo, *args, author=AUTHOR):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME=author, GIT_COMMITTER_NAME=author,
               GIT_AUTHOR_EMAIL=MAIL, GIT_COMMITTER_EMAIL=MAIL, TZ="UTC")
    for key in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        env[key] = "@" + str(10 ** 9) + " +0000"
    return subprocess.check_output(["git", "-C", str(repo), *args], env=env)


@pytest.fixture
def fresh(tmp_path):
    root = tmp_path / "candidate"
    root.mkdir()
    git(root, "init", "-q", "--template=", "-b", "main")
    return root


@pytest.fixture
def repo(fresh):
    root = fresh
    (root / "README.md").write_text("public\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Base")
    return root


def check(repo, code, *args, words="", file="", hidden=()):
    env = dict(os.environ, APPLY_AUDIT_WORDS=words, APPLY_AUDIT_WORDS_FILE=str(file))
    result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--repo",
                             str(repo), *map(str, args)], capture_output=True, env=env)
    output = (result.stdout + result.stderr).decode()
    assert all(x not in output for x in (str(repo), BAIT, "Traceback", *hidden))
    assert result.returncode == code, output
    assert output and not result.stderr
    return output


def test_clean_short_ids(repo):
    rng = random.Random(1)
    (repo / "ids").write_text("\n".join("%016x" % rng.getrandbits(64) for _ in range(200)))
    check(repo, 0, "--worktree", "--index", "--history")


@pytest.mark.parametrize("kind", range(24))
def test_synthetic_markers(repo, kind):
    bad_host = "portal" + "." + "invalid"
    samples = [
        "/" + "Us" + "ers/" + BAIT,
        "\\".join(["C:", "Us" + "ers", BAIT]),
        "%252f" + "vo" + "lumes%252f" + BAIT,
        "／Ho" + "\u200bme／" + BAIT,
        "~" + "/" + BAIT,
        "unit" + "@" + bad_host,
        "13" + "0" * 9,
        "s" + "k-" + "q" * 24,
        "gh" + "p_" + "x" * 32,
        "AI" + "za" + "x" * 35,
        "xo" + "xb-" + "y" * 30,
        ".".join(["ey" + "J" + "a" * 12, "b" * 15, "c" * 22]),
        "-" * 5 + "BEGIN " + "PRIVATE KEY" + "-" * 5,
        "Authoriz" + "ation: " + "Bear" + "er " + BAIT,
        "coo" + "kie=" + BAIT,
        "127." + "0.0.1:" + str(7000 + 800),
        "".join(map(chr, range(65, 91))),
        "".join("%x" % (i % 16) for i in range(40)),
        "https" + "://" + bad_host,
        "jobs.example.com" + "." + "invalid",
        "https" + ":/" + "/jobs.example.com" + "/positions/demo-a" + "?next=x",
        "https" + "://" + BAIT + "@" + "jobs.example.com" + "/positions/demo-b",
        "CS" + "RF_" + "TOKEN=" + BAIT,
        "sch" + "ool: " + BAIT,
    ]
    value = samples[kind]
    (repo / ".hidden").write_text(value, encoding="utf-8")
    check(repo, 1, "--worktree", hidden=(value,))


def test_separate_index_and_ignored(repo):
    path = repo / "README.md"
    path.write_text(BAIT)
    git(repo, "add", path.name)
    path.write_text("public")
    check(repo, 0, "--worktree", words=BAIT)
    check(repo, 1, "--index", words=BAIT)
    (repo / ".gitignore").write_text("hidden\n")
    (repo / "hidden").write_text(BAIT.upper())
    check(repo, 1, "--worktree", words=BAIT)


@pytest.mark.parametrize("variant", ["branch", "tag", "deleted", "author", "path", "ref"])
def test_whole_history(repo, variant):
    if variant == "branch":
        git(repo, "checkout", "-qb", "other")
    if variant in {"tag", "ref"}:
        git(repo, "tag", "-a", BAIT if variant == "ref" else "sample", "-m",
            BAIT if variant == "tag" else "note")
    else:
        path = repo / (BAIT if variant == "path" else "sample")
        path.write_text(BAIT if variant in {"branch", "deleted"} else "ok")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "Add", author=BAIT if variant == "author" else AUTHOR)
        git(repo, "rm", "-q", path.name)
        git(repo, "commit", "-qm", "Drop")
        if variant == "branch":
            git(repo, "checkout", "-q", "main")
    check(repo, 1, "--history", words="" if variant == "author" else BAIT)


def test_private_file(repo):
    words = repo / ".privacy.local"
    words.write_text(BAIT)
    words.chmod(0o600)
    (repo / ".gitignore").write_text(words.name + "\n")
    check(repo, 0, "--worktree", file=words)
    (repo / "README.md").write_text(BAIT)
    check(repo, 1, "--worktree", file=words)
    words.chmod(0o644)
    check(repo, 2, "--worktree", file=words)
    words.chmod(0o600)
    git(repo, "add", "-f", words.name)
    check(repo, 2, "--worktree", file=words)


def test_incomplete_wins(repo):
    (repo / "note").write_text(BAIT)
    (repo / "link").symlink_to("note")
    check(repo, 2, "--worktree", words=BAIT)
    check(repo, 2, "--history", file=repo.parent / "missing")
    check(repo, 2, "--release")
    check(repo, 2, "--" + BAIT)
    check(repo.parent, 2, "--history")
    (repo / ".git" / "shallow").write_bytes(git(repo, "rev-parse", "HEAD"))
    check(repo, 2, "--history")


def test_unmerged_branch_without_bait(repo):
    git(repo, "checkout", "-qb", "side")
    git(repo, "commit", "--allow-empty", "-qm", "Side")
    git(repo, "checkout", "-q", "main")
    check(repo, 1, "--history")


@pytest.mark.parametrize("marker", range(6))
def test_masked_contacts(repo, marker):
    candidates = [
        "name" + ": " + BAIT,
        "tel" + " = " + str(10 ** 9),
        "smt" + "p_server: localhost",
        "private" + "." + "museum",
        "jobs.example.com" + "." + "anywhere",
        "web" + "." + "recruitment",
    ]
    (repo / "note").write_text(candidates[marker])
    check(repo, 1, "--worktree")


@pytest.mark.parametrize("form", ["plain", "json", "wide", "narrow", "nested", "quoted"])
def test_unicode_word_forms(repo, form):
    import json
    from urllib.parse import quote

    term = "synthetic" + chr(0x20000) + "word"
    mixed = term.upper()
    escape = chr(92)
    values = {
        "plain": mixed,
        "json": json.dumps(mixed),
        "wide": "".join(escape + "U%08X" % ord(c) for c in mixed),
        "narrow": "".join(escape + "u%04x" % ord(c) for c in BAIT),
        "nested": json.dumps(json.dumps(mixed)),
        "quoted": quote(json.dumps(mixed)),
    }
    marker = values[form]
    (repo / "README.md").write_text(marker)
    check(repo, 1, "--worktree", words=BAIT if form == "narrow" else term,
          hidden=(marker, term))


@pytest.mark.parametrize("tail", ["uD840", "uDD00", "U00110000", "U0000DE00", "U0001G000",
                                  "uZZZZ", "UZZZZZZZZ", "u12"])
def test_bad_unicode_escapes(repo, tail):
    (repo / "README.md").write_text(chr(92) + tail)
    check(repo, 2, "--worktree")


@pytest.mark.parametrize("kind", ["phone", "mobile", "name", "unit", "single", "colon"])
def test_labeled_contact_and_quoted_key(repo, kind):
    number = "13" + "0" * 9
    cases = {
        "ph" + "one": "联系" + "电话" + number + "。",
        "mobile": "手" + "机" + number + "请联系",
        "name": '{"姓' + '名":"' + BAIT + '"}',
        "unit": '{"申请' + '单位":"' + BAIT + '"}',
        "single": "'身" + "份证'：" + BAIT,
        "colon": "姓" + "名：" + BAIT,
    }
    (repo / "README.md").write_text(cases[kind])
    check(repo, 1, "--worktree", hidden=(number,))


def test_short_hex_near_label(repo):
    marker = "abc" + "13" + "0" * 9 + "ef"
    other = "13" + "0" * 9 + "abcde"
    (repo / "README.md").write_text("联系" + "电话" + marker + "\n" + marker
                                    + "\n" + "联系" + "电话" + other)
    check(repo, 0, "--worktree")


@pytest.mark.parametrize("context", ["sentence", "assignment", "json", "idn", "puny", "comment"])
def test_inline_domains(repo, context):
    host = "recruiting" + "." + "museum"
    unicode_host = "示例" + chr(0x3002) + "博物馆"
    lines = {
        "sentence": "Portal: " + host + ".",
        "assignment": "PORTAL=" + host,
        "json": '{"portal":"' + host + '"}',
        "idn": "地点 " + unicode_host + "。",
        "puny": "Portal: " + unicode_host.encode("idna").decode(),
        "comment": "# see " + host + " for details",
    }
    name = "snippet.py" if context == "comment" else "README.md"
    (repo / name).write_text(lines[context])
    check(repo, 1, "--worktree", hidden=(host, unicode_host))


def test_domain_context_controls(repo):
    (repo / "README.md").write_text(
        "Read README.md, config/jobs.example.json and scripts/privacy_audit.py.\n"
        "Use profile.name, profile.email and apply_harness.policy.\n"
        "Call json.dumps and os.path.join in the example.\n")
    (repo / "snippet.py").write_text("result = record.receipt\nimport json\nprint(json.dumps(result))\n")
    check(repo, 0, "--worktree")


@pytest.mark.parametrize("case", ["standalone", "single", "escaped", "comment", "invalid", "open"])
def test_python_text_ranges(repo, case):
    host = "recruiting" + "." + "museum"
    sources = {
        "standalone": host,
        "single": 'value = "Portal: ' + host + '"',
        "escaped": 'value = "quoted ' + chr(92) + '" then ' + host + '"',
        "comment": 'value = "#"  # Portal: ' + host,
        "invalid": "not valid syntax\nPortal: " + host,
        "open": '"""Incomplete\nPortal: ' + host,
    }
    (repo / "module.py").write_text(sources[case])
    output = check(repo, 1, "--worktree", hidden=(host,))
    assert "P05 worktree " in output


def test_python_code_beside_text(repo):
    field = "record" + ".reference"
    (repo / "module.py").write_text(
        '"""Use json.dumps and os.path.join in this example."""\n'
        'tag = "#" + ' + field + '\n'
        'value = json.dumps(os.path.join("one", "two"))  # ordinary comment\n'
        'text = f"{' + field + '}"\n')
    check(repo, 0, "--worktree")


def test_binary(repo):
    (repo / "note").write_bytes(b"\x00\xff")
    check(repo, 2, "--worktree")


@pytest.mark.parametrize("case", range(10))
def test_more_private_markers(repo, case):
    markers = [
        "pro" + "xy_port=" + str(7000 + 700),
        "secret" + "_key=" + BAIT,
        "申请" + "单位：" + BAIT,
        "site" + "." + "招聘",
        "jobs.example.com" + "/other",
        "unit" + "@" + "invalid" + ".tld",
        "https:" + "/" * 2 + "jobs.example.com" + "/positions/demo-d",
        "https:" + "/" * 2 + "jobs.example.com" + "/positions/demo-a" + "#x",
        "".join(chr(92) + "u%04x" % ord(c) for c in BAIT),
        "coo" + "kies: [" + BAIT + "]",
    ]
    (repo / "note").write_text(markers[case])
    check(repo, 1, "--worktree", words=BAIT if case == 8 else "")


@pytest.mark.parametrize("damage", ["over", "encoding", "folder", "missing", "conflict"])
def test_reject_partial(repo, damage):
    path = repo / "bad"
    if damage == "missing":
        oid = git(repo, "rev-parse", "HEAD:README.md").decode().strip()
        (repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        check(repo, 2, "--history")
    elif damage == "conflict":
        git(repo, "checkout", "-qb", "other")
        for branch in ("other", "main"):
            git(repo, "checkout", "-q", branch)
            (repo / "README.md").write_text(branch)
            git(repo, "commit", "-qam", "Edit")
        with pytest.raises(subprocess.CalledProcessError):
            git(repo, "merge", "other")
        check(repo, 2, "--index")
    else:
        if damage == "folder":
            path.symlink_to("..")
        else:
            path.write_bytes(b"x" * (1024 * 1024 + 1) if damage == "over" else b"\xff")
        check(repo, 2, "--worktree")


def test_word_file_cannot_be_archived(repo):
    words = repo / ".privacy.local"
    words.write_text(BAIT)
    words.chmod(0o600)
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Fixture")
    git(repo, "rm", "-q", "--cached", words.name)
    git(repo, "commit", "-qm", "Drop")
    (repo / ".gitignore").write_text(words.name + "\n")
    check(repo, 2, "--worktree", file=words)


def test_public_integration_metadata(repo):
    git(repo, "checkout", "-qb", "topic")
    git(repo, "commit", "--allow-empty", "-qm", "Topic", author="Example Contributor")
    git(repo, "checkout", "-q", "main")
    git(repo, "commit", "--allow-empty", "-qm", "Main")
    git(repo, "merge", "--no-ff", "-qm", "Merge", "topic", author="Example Integration")
    git(repo, "checkout", "-q", "--detach")
    assert len(git(repo, "rev-list", "--parents", "-1", "HEAD").split()) == 3
    check(repo, 0, "--worktree", "--index", words=BAIT)
    check(repo, 1, "--history", words=BAIT)


def test_public_ci_script(repo):
    import shutil
    import textwrap

    flow = (SCRIPT.parents[1] / ".github" / "workflows" / "ci.yml").read_text()
    commands = textwrap.dedent(flow.split("run: |\n", 1)[1])
    assert "--history" not in commands and "--release" not in commands
    assert "--worktree" in commands and "--index" in commands
    start = commands.index("marker=")
    (repo / "scripts").mkdir()
    shutil.copyfile(SCRIPT, repo / "scripts" / SCRIPT.name)
    (repo / "workflow.yml").write_text(flow)
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Ordinary", author="Example Contributor")
    tools = repo.parent / "tools"
    tools.mkdir()
    (tools / "python").symlink_to(sys.executable)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"])
    result = subprocess.run(["bash", "-eo", "pipefail", "-c", commands[start:]],
                            cwd=repo, env=env, text=True, capture_output=True)
    assert result.returncode == 0
    assert not result.stderr
    summary, confirmation = result.stdout.splitlines()
    assert re.fullmatch(r"S00 total [1-9]\d* 0", summary)
    assert confirmation == "Synthetic detection verified"
    check(repo, 1, "--history")


@pytest.mark.parametrize("damage", ["clean", "extra", "duplicate", "modified", "trailing", "nested",
                                    "parent", "author", "surrogate", "wide", "contact", "key", "inline",
                                    "doc_bare", "doc_caption", "doc_control"])
def test_frozen_package(fresh, damage):
    repo = fresh
    import gzip
    from scripts.privacy_audit import FILES, canonical_tar

    files = {name: b"public\n" for name in FILES}
    for name in files:
        if name.endswith(".svg"):
            files[name] = (SCRIPT.parents[1] / name).read_bytes()
    for name in ("config/profile.example.yaml", "config/jobs.example.json"):
        files[name] = (SCRIPT.parents[1] / name).read_bytes()
    import json
    markers = {
        "surrogate": json.dumps(BAIT + chr(0x20000)),
        "wide": "".join(chr(92) + "U%08X" % ord(c) for c in BAIT),
        "contact": "联系" + "电话" + "13" + "0" * 9 + "。",
        "key": '{"姓' + '名":"' + "sample" + '"}',
        "inline": "Portal: " + "recruiting" + "." + "museum",
    }
    if damage in markers:
        files["README.md"] += markers[damage].encode()
    host = "recruiting" + "." + "museum"
    docs = {"doc_bare": host, "doc_caption": "Portal: " + host,
            "doc_control": "Use json.dumps and os.path.join."}
    if damage in docs:
        import ast
        source = '"""Example\n' + docs[damage] + '\n"""\n'
        assert ast.get_docstring(ast.parse(source)).splitlines()[1] == docs[damage]
        files["apply_harness/__init__.py"] = source.encode()
    for name, data in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-qm", "Package", author="Example Integration" if damage == "author" else AUTHOR)
    if damage == "parent":
        git(repo, "commit", "--allow-empty", "-qm", "Extra")
    archive = repo.parent / "review.tar.gz"
    if damage == "extra":
        files[BAIT] = b"extra\n"
    if damage == "modified":
        files["README.md"] = b"changed\n"
    if damage == "nested":
        files["inner.tar.gz"] = b"data"
    raw = canonical_tar(files)
    if damage == "duplicate":
        raw = raw[:1024] + raw
    with archive.open("wb") as stream:
        with gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as zipped:
            zipped.write(raw)
    if damage == "trailing":
        with archive.open("ab") as stream:
            stream.write(BAIT.encode())
    term = BAIT + chr(0x20000) if damage == "surrogate" else BAIT
    code = int(damage not in {"clean", "doc_control"})
    if damage in docs:
        for args in (("--worktree",), ("--index",), ("--worktree", "--index")):
            scan = check(repo, code, *args, words=term, hidden=(host,))
            if code:
                assert any(line.startswith("P05 " + args[0][2:] + " ") and line.endswith(" 2")
                           for line in scan.splitlines())
    output = check(repo, code, "--release", "--artifact", archive, words=term,
                   hidden=(markers[damage],) if damage in markers else (host,))
    if damage in docs and code:
        assert any(line.startswith("P05 worktree ") and line.endswith(" 2")
                   for line in output.splitlines())
    if damage in markers:
        expected = {"surrogate": "P00", "wide": "P00", "contact": "P02", "key": "P02", "inline": "P05"}
        assert expected[damage] + " worktree " in output
    if damage in {"parent", "author"}:
        assert ("G04" if damage == "parent" else "G01") in output


def test_artifact_injection(repo):
    path = repo.parent / "source.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        info = tarfile.TarInfo("../" + BAIT)
        info.size = len(BAIT)
        archive.addfile(info, io.BytesIO(BAIT.encode()))
    check(repo, 2, "--release", "--artifact", path)
    check(repo, 1, "--release", "--artifact", path, words=BAIT)
