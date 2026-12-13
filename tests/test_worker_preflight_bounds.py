"""Resource and input boundaries independent of the installed Atlas wheel."""
import os
import subprocess
import sys
from time import monotonic

import pytest

from scripts.atlas_worker_preflight import MAX_RESPONSE, Blocked, repo_path, run, unlinked


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_stream_overflow_is_stopped(tmp_path, stream):
    code = f"import sys,time; sys.{stream}.buffer.write(b'x'*{MAX_RESPONSE + 8192}); sys.{stream}.flush(); time.sleep(10)"
    started = monotonic()
    with pytest.raises(Blocked, match="exceeds"):
        run([sys.executable, "-c", code], tmp_path, started + 3, "overflow")
    assert monotonic() - started < 5


def test_timeout_is_stopped(tmp_path):
    with pytest.raises(Blocked, match="deadline"):
        run([sys.executable, "-c", "import time; time.sleep(10)"],
            tmp_path, monotonic() + 0.15, "timeout")


def test_stderr_and_nonzero_are_not_disclosed(tmp_path):
    with pytest.raises(Blocked, match="exited 7") as exc:
        run([sys.executable, "-c", "import sys; print('secret',file=sys.stderr); sys.exit(7)"],
            tmp_path, monotonic() + 3, "failure")
    assert "secret" not in str(exc.value)


@pytest.mark.parametrize("path", ["../a.py", "a/../b.py", "/a", "C:/a", "a\\b", ".git/x", ".repomind/x", "-a", "a\n"])
def test_unsafe_relative_paths(path):
    with pytest.raises(Blocked):
        repo_path(path)


def test_parent_junction_or_symlink_is_rejected(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "file.py").touch()
    link = tmp_path / "link"
    if os.name == "nt":
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True)
        if result.returncode:
            pytest.skip("Junction creation unavailable")
    else:
        link.symlink_to(target, target_is_directory=True)
    try:
        with pytest.raises(Blocked, match="linked"):
            unlinked(link / "file.py")
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()
