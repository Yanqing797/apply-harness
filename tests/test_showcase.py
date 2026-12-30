"""Offline regressions for the public example, its documentation and export."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from apply_harness.cli import main
from apply_harness.policy import plan
from apply_harness.types import load_jobs
from scripts.privacy_audit import Audit, FILES, SVG_NS, canonical_tar, static_svg

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "config/jobs.example.json"
SHOW = ROOT / "docs/showcase"
ASSETS = {"python.svg", "privacy.svg", "license.svg",
          "hero-banner.svg", "architecture.svg", "lifecycle-state.svg", "adapter-matrix.svg"}


def preview(items):
    jobs, rejected = load_jobs(json.dumps({"jobs": items}))
    snapshot = dict(version=0, attempts={}, cooldowns={})
    return plan(snapshot, jobs, 1), rejected


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.items = json.loads(DEMO.read_bytes())["jobs"]

    def test_add_remove_update(self):
        original, _ = preview(self.items)
        added = dict(self.items[0], url=self.items[0]["url"] + "-extra", priority=1)
        self.items.append(added)
        expanded, rejected = preview(self.items)
        self.assertFalse(rejected)
        self.assertEqual(len(expanded.choices), 4)
        first = expanded.choices[0]
        added["title"] = "更新后的模拟岗位"
        changed, _ = preview(self.items)
        self.assertEqual(changed.choices[0].key, first.key)
        self.assertEqual(changed.choices[0].title, added["title"])
        self.assertNotEqual(expanded.inputs, changed.inputs)
        self.items.pop()
        self.assertTrue(preview(self.items)[0] == original, "Queue did not revert")

    def test_unknown_origin_does_not_expand_permissions(self):
        self.items.insert(1, dict(self.items[0], url="https:" + "/" * 2 + "unknown" + ".invalid"))
        result, rejected = preview(self.items)
        self.assertEqual(rejected, (2,))
        self.assertEqual(len(result.choices), 3)

    def test_empty(self):
        self.assertEqual(preview([])[0].choices, ())
        for raw in (b"", b"{}", b"null"):
            with self.assertRaises(ValueError):
                load_jobs(raw)

    def test_bad_rows(self):
        self.items[1:1] = [None, {"unit": "Example"}, 42]
        result, rejected = preview(self.items)
        self.assertEqual(rejected, (2, 3, 4))
        self.assertEqual(len(result.choices), 3)

    def test_corrupt_json_line(self):
        for raw in (b'{"jobs":[\n{},\n!\n]}', b'{"jobs":[]}\n{', b'{"jobs":[],"jobs":[]}'):
            with self.assertRaises(ValueError):
                load_jobs(raw)


@unittest.skipUnless(shutil.which("node"), "JavaScript regressions require Node 18+")
class ImportTests(unittest.TestCase):
    def run_board(self, scenario):
        # Execute the page's own board, including the input and drop handlers.
        page = (SHOW / "index.html").read_text(encoding="utf-8")
        start = page.index("const examples = ")
        board = page[start:page.index("</script>", start)]
        setup = """
        const assert = require("assert");
        const nodes = {};
        const element = () => ({
            append() {}, replaceChildren() {}, insertRow: element,
            style: {}, setAttribute() {}, dataset: {},
            classList: {add() {}, remove() {}}
        });
        const el = id => nodes[id] ??= element();
        const performance = {now: () => 0};
        const requestAnimationFrame = cb => 0, cancelAnimationFrame = () => {};
        const matchMedia = () => ({matches: false});
        const document = {documentElement: {dataset: {}}, createElement: element,
                          getElementById: el, querySelector: () => element()};
        const window = {document, performance, requestAnimationFrame, cancelAnimationFrame, matchMedia};
        const message = () => el("status").textContent;
        const sample = () => '[{"id":"new","state":"confirmed"}]';
        const limit = 2 * 1024 * 1024;
        const select = file => el("file").onchange({target: {files: [file]}});
        const dropFile = file => window["ondrop"]({
            preventDefault() {}, dataTransfer: {files: [file]}
        });
        """
        source = (setup + board + "\n(async () => {\n" + scenario
                  + "\nrequire('console').log('ok'); })();")
        result = subprocess.run(["node", "--unhandled-rejections=strict", "-"],
                                input=source, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, "Dashboard scenario failed")
        self.assertTrue(result.stdout == "ok\n", "Dashboard scenario did not finish")

    def test_file_size_checked_before_read(self):
        self.run_board("""
        select({size: limit, text: () => sample().padEnd(limit)});
        await new Promise(resolve => setImmediate(resolve));
        assert(entries[0].id === "new");
        const previous = entries;
        let reads = 0;
        for (const send of [dropFile, select]) {
            send({size: limit + 1, text() { reads++; return "[]"; }});
            assert(reads === 0 && entries === previous);
            assert(message().includes("2 MiB") && message().includes("原看板已保留"));
        }
        """)

    def test_out_of_order_reads_and_reset(self):
        self.run_board("""
        for (const action of ["success", "failure", "oversize", "reset"]) {
            let finish, fail;
            const slow = new Promise((resolve, reject) => { finish = resolve; fail = reject; });
            const pending = load([{size: 2, text: () => slow}]);
            if (action === "reset") {
                el("reset").onclick();
                assert(entries === examples);
            } else if (action === "oversize") {
                dropFile({size: limit + 1});
                assert(message().includes("2 MiB"));
            } else {
                await load([{size: sample().length, text: sample}]);
                assert(entries[0].id === "new" && !message());
            }
            const current = entries, status = message();
            if (action === "failure") fail(Error());
            else finish("[]");
            await pending;
            assert(entries === current && message() === status);
        }
        """)


class PublicationTests(unittest.TestCase):
    def test_ci_workflow_matrix_and_actions(self):
        flow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("runs-on: ${{ matrix.os }}", flow)
        self.assertIn("fail-fast: false", flow)
        self.assertIn("python-version: ${{ matrix.python }}", flow)
        self.assertIn("MASK: ${{ matrix.mask }}", flow)
        self.assertIn('umask "$MASK"', flow)
        matrix = flow.split("include:", 1)[1].split("steps:", 1)[0]
        rows = re.findall(r'(?m)^ *- os: (\S+)\s+python: "([\d.]+)"\s+mask: "(\d+)"', matrix)
        versions = [("ubuntu-22.04", "3.9"), ("ubuntu-latest", "3.11"), ("ubuntu-latest", "3.14")]
        self.assertCountEqual(rows, [(os_name, version, mask) for os_name, version in versions
                                     for mask in ("022", "077")])
        for action in ("checkout", "setup-python"):
            majors = re.findall(r"uses: actions/" + action + r"@v(\d+)\b", flow)
            self.assertTrue(majors and all(int(major) >= 6 for major in majors), action)

    def test_links(self):
        for name in ("README.md", "README.en.md", "README_ZH.md"):
            page = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotRegex(page, r"(?i)https?://|\bgithub\.io\b", name)
            links = re.findall(r'\]\(([^)]+)\)|(?:href|src)="([^"]+)"', page)
            targets = {markdown or html for markdown, html in links}
            self.assertTrue(("README.en.md" if name == "README.md" else "README.md") in targets, name)
            for target in targets:
                self.assertTrue(target in FILES, f"Unexpected link in {name}")
                self.assertTrue((ROOT / target).is_file(), f"Missing link target in {name}")
            if name != "README_ZH.md":
                self.assertTrue("Python 3.9+" in page, name)
                self.assertTrue({Path(f).name for f in targets if f.endswith(".svg")} == ASSETS, name)
                self.assertTrue("docs/showcase/index.html" in targets, name)
                self.assertTrue("docs/showcase/run.schema.json" in targets, name)
                snippet = page.split("~~~python\n")[1].split("~~~")[0]
                result = subprocess.run([sys.executable, "-B", "-"], input=snippet,
                                        cwd=ROOT, text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, name)
                self.assertTrue(result.stdout == "2\n3\n", name)

    def test_svg(self):
        for name in ASSETS:
            raw = (ROOT / "docs/assets" / name).read_bytes()
            self.assertTrue(static_svg(raw), name)
            if name == "python.svg":
                self.assertTrue(b"Python 3.9+" in raw, name)
            root = ET.fromstring(raw)
            self.assertTrue(root.findtext("{" + SVG_NS + "}title"))
            self.assertFalse(any(chr(0xfffd) in part for part in root.itertext()), name)
            ids = {node.get("id") for node in root.iter()}
            for ref in re.findall(r"url\(#([^)]+)\)", raw.decode()):
                self.assertTrue(ref in ids, name)

    def test_mock_export_and_embedded_fixture(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["demo", "--json"]), 0)
        rows = json.loads(output.getvalue())
        schema = json.loads((SHOW / "run.schema.json").read_bytes())
        page = (SHOW / "index.html").read_text(encoding="utf-8")
        sample = json.loads(page.split("const examples = ")[1].split(";")[0])
        self.assertTrue(rows == sample, "Mock export differs from the embedded sample")
        spec = schema["items"]
        self.assertFalse(spec["additionalProperties"])
        self.assertEqual([row["state"] for row in rows], spec["properties"]["state"]["enum"])
        for row in rows:
            self.assertEqual(set(row), set(spec["required"]))
            self.assertRegex(row["id"], spec["properties"]["id"]["pattern"])
        for target in re.findall(r'href="#([^"]+)"', page):
            self.assertTrue('id="' + target + '"' in page, "Missing dashboard anchor")


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The distributed archive has no Git metadata.
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.repo = Path(directory.name)
        subprocess.run(["git", "init", "-q", "--template=", str(cls.repo)], check=True)

    def test_scan_all_public_formats(self):
        for name in ("README.md", "docs/note.md", "docs/assets/chart.svg", "docs/showcase/index.html",
                     "config/custom.json", "tests/test_example.py"):
            audit = Audit(self.repo)
            audit.words.add("synthetic-marker")
            raw = b"synthetic-marker"
            if name.endswith(".svg"):
                raw = (ROOT / "docs/assets/architecture.svg").read_bytes().replace(b"<title>", b"<title>" + raw)
            with redirect_stdout(StringIO()) as output:
                audit.entry(name, raw, "worktree")
            self.assertTrue("P00 worktree" in output.getvalue(), name)

    def test_html_encoded_contact_and_script_text(self):
        host = "hidden" + ".museum"
        cases = [
            "unit&#64;hidden" + ".invalid",
            '<script src="' + host + '"></script>',
            '<script data-label="' + host + '">\n</script>',
            '<script>const t = "' + host + '";</script>',
        ]
        for body in (
            "HOST", 'const t = "HOST";', "const t = 'HOST';", r'const t = "quoted \" HOST";',
            "// HOST", "/*\nHOST\n*/", "/*\nsee HOST\n*/", "const t = `label: ${x} HOST`;",
            "const t = `label:\nsee HOST\n`;", "const t = `label: ${'HOST'}`;",
            "const x = hidden" + ".com;", "const x = HOST + 'oops", 'const x = HOST + "oops',
            'const x = "hidden&#46;museum";', 'const x = "hidden' + '%2emuseum";',
        ):
            cases.append("<script>\n" + body.replace("HOST", host) + "\n</script>")
        for index, raw in enumerate(cases):
            audit = Audit(self.repo)
            with redirect_stdout(StringIO()) as output:
                audit.entry("index.html", raw.encode(), "index")
            self.assertIn("P05 index", output.getvalue(), index)

    def test_script_members_are_code(self):
        body = ("const dt = Math" + ".min(0.05, performance" + ".now());\n"
                "const t = `label: ${scenario" + ".steps}`;\n"
                "el" + ".classList" + ".add('on'); ctx" + ".lineTo(0, 1);")
        audit = Audit(self.repo)
        with redirect_stdout(StringIO()) as output:
            audit.entry("index.html", ("<script>\n" + body + "\n</script>").encode(), "index")
        self.assertEqual(audit.hits, 0, output.getvalue())

    def test_current_tree_anonymous_release_dry_run(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory) / "snapshot"
            archive = Path(directory) / "source.tar.gz"
            env = dict(PATH=os.environ["PATH"], GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
            for role in ("AUTHOR", "COMMITTER"):
                env["GIT_" + role + "_NAME"] = "Apply Harness Contributors"
                env["GIT_" + role + "_EMAIL"] = "contributors@example.com"
                env["GIT_" + role + "_DATE"] = "@1700000000 +0000"
            repo.mkdir()
            files = {name: (ROOT / name).read_bytes() for name in FILES}
            for name, data in files.items():
                target = repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            for args in (["init", "-q", "--template=", "-b", "main"], ["add", "-f", "."],
                         ["commit", "-qm", "Snapshot"]):
                subprocess.run(["git", *args], cwd=repo, env=env, check=True)
            with archive.open("wb") as stream:
                with gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as zipped:
                    zipped.write(canonical_tar(files))
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(ROOT / "scripts/privacy_audit.py"),
                 "--release", "--repo", str(repo), "--artifact", str(archive)],
                env=dict(PATH=os.environ["PATH"], APPLY_AUDIT_WORDS=secrets.token_hex(12)),
                cwd=directory, text=True, capture_output=True, timeout=60)
            self.assertEqual(result.stderr, "")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertRegex(result.stdout, r"^S00 total [1-9]\d* 0\n$")

    def test_reject_active_svg(self):
        for extra in ("<script/>", "<image/>", "<g onload='x'/>", "<path fill='url(x)'/>"):
            data = '<svg xmlns="' + SVG_NS + '">' + extra + '</svg>'
            self.assertFalse(static_svg(data.encode()))
