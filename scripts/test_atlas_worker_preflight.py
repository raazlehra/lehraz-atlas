"""Integration tests using the actual b14 executable and a synthetic Git repo."""
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROBE = Path(__file__).with_name("atlas_worker_preflight.py")
ATLAS = os.environ.get("ATLAS_EXE")


@unittest.skipUnless(ATLAS, "Set ATLAS_EXE to the absolute path to a trusted b14 executable")
class WorkerSmoke(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Atlas Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgSign", "false")
        self.write("school/__init__.py", "")
        self.write("school/fees.py", "def tuition_total(cents: int, off: int) -> int:\n    return cents - off\n")
        self.write("tests/test_fees.py", "from school.fees import tuition_total\n\ndef test_total():\n    assert tuition_total(100, 10) == 90\n")
        self.write("tests/test_unrelated.py", "def test_unrelated():\n    assert True\n")
        self.write("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
        self.git("add", ".")
        self.git("commit", "-qm", "synthetic")
        self.commit = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True,
                                       env={k: v for k, v in os.environ.items()
                                            if not k.upper().startswith("GIT_")})

    def write(self, filename, text):
        p = self.root / filename
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def probe(self, *, commit=None, flag=True, source="school/fees.py",
              test="tests/test_fees.py", version="2.0.0b14", expected_rc=0, digest=None):
        args = [sys.executable, str(PROBE), "--atlas", ATLAS, "--repo", str(self.root),
                "--atlas-sha256", digest or hashlib.sha256(Path(ATLAS).read_bytes()).hexdigest(),
                "--expected-commit", commit or self.commit, "--source", source, "--test", test,
                "--expected-atlas-version", version, "--task", "Review tuition_total and test_fees"]
        p = subprocess.run(args + (["--disposable"] if flag else []),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, expected_rc, p.stdout + p.stderr)
        report = json.loads(p.stdout)
        self.assertFalse(report["recommended_commands_executed"])
        self.assertEqual(report["provider_calls"], 0)
        self.assertNotIn(str(self.root), p.stdout)
        return report

    def test_initializes_and_refreshes_real_b14(self):
        cold = self.probe()
        self.assertEqual(cold["index_action"], "init")
        self.assertEqual(cold["matched_test_count"], 1)
        self.assertTrue(cold["source_found"])
        warm = self.probe()
        self.assertEqual(warm["index_action"], "refresh")
        self.assertEqual(warm["indexed_files"], cold["indexed_files"])
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")

    def test_requires_disposable_confirmation(self):
        self.assertIn("disposable", self.probe(flag=False, expected_rc=2)["reason"])
        self.assertFalse((self.root / ".repomind").exists())

    def test_rejects_wrong_commit_before_init(self):
        self.assertIn("pinned revision", self.probe(commit="0" * 40, expected_rc=2)["reason"])
        self.assertFalse((self.root / ".repomind").exists())

    def test_rejects_wrong_atlas_version_before_init(self):
        self.assertIn("expected version", self.probe(version="9.9.9", expected_rc=2)["reason"])
        self.assertFalse((self.root / ".repomind").exists())

    def test_rejects_dirty_tracked_checkout(self):
        self.write("school/fees.py", "# uncommitted change\n")
        self.assertIn("Tracked files differ", self.probe(expected_rc=2)["reason"])
        self.assertFalse((self.root / ".repomind").exists())

    def test_rejects_unexpected_untracked_files(self):
        self.write("school/other.py", "extra = 1\n")
        self.assertIn("untracked", self.probe(expected_rc=2)["reason"])
        self.assertFalse((self.root / ".repomind").exists())

    def test_rejects_path_outside_checkout(self):
        self.assertIn("repository-relative", self.probe(source="../outside.py", expected_rc=2)["reason"])

    def test_missing_evidence_is_blocked(self):
        report = self.probe(test="tests/test_unrelated.py", expected_rc=2)
        self.assertEqual(report["matched_test_count"], 0)
        self.assertIn("Git fallback", report["reason"])

    def test_rejects_changed_executable_before_init(self):
        self.assertIn("SHA-256", self.probe(digest="0" * 64, expected_rc=2)["reason"])
        self.assertFalse((self.root / ".repomind").exists())

    def test_preserves_staged_git_index_on_rejection(self):
        self.write("school/fees.py", "# staged change\n")
        self.git("add", "school/fees.py")
        before = (self.root / ".git/index").read_bytes()
        self.assertIn("Tracked files differ", self.probe(expected_rc=2)["reason"])
        self.assertEqual((self.root / ".git/index").read_bytes(), before)

    def test_configured_git_filters_are_not_executed(self):
        self.write(".gitattributes", "*.py filter=preflight-sentinel\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-qm", "filter fixture")
        self.commit = self.git("rev-parse", "HEAD").strip()
        self.git("config", "filter.preflight-sentinel.clean", "touch FILTER_EXECUTED")
        # Force Git to inspect content instead of trusting the cached stat.
        path = self.root / "school/fees.py"
        times = path.stat()
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns + 5_000_000_000))
        self.probe()
        self.assertFalse((self.root / "FILTER_EXECUTED").exists())

    def test_refresh_preserves_manual_memory_and_index_identity(self):
        self.probe()
        import sqlite3
        index = self.root / ".repomind/index.sqlite3"
        identity = index.stat().st_ino
        subprocess.run([ATLAS, "memory", "add", "-C", str(self.root),
                        "--category", "workflow", "Synthetic preservation sentinel.",
                        "--format", "json"], check=True, capture_output=True)
        with contextlib.closing(sqlite3.connect(index)) as db:
            before = db.execute("SELECT * FROM memory WHERE source_type='manual'").fetchall()
        self.assertTrue(before)
        self.probe()
        self.assertEqual(index.stat().st_ino, identity)
        with contextlib.closing(sqlite3.connect(index)) as db:
            self.assertEqual(db.execute("SELECT * FROM memory WHERE source_type='manual'").fetchall(), before)

    def test_rejects_existing_incomplete_index_without_replacing_it(self):
        self.write(".repomind/sentinel", "preserve")
        self.assertIn("incomplete", self.probe(expected_rc=2)["reason"])
        self.assertEqual((self.root / ".repomind/sentinel").read_text(), "preserve")

    def test_rejects_linked_index_sidecar(self):
        self.probe()
        outside = self.root.parent / (self.root.name + "-sentinel")
        outside.write_text("preserve")
        self.addCleanup(outside.unlink)
        sidecar = self.root / ".repomind/index.sqlite3-journal"
        try:
            os.link(outside, sidecar)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertIn("hard-linked", self.probe(expected_rc=2)["reason"])
        self.assertEqual(outside.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
