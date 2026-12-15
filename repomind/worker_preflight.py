# mypy: ignore-errors
"""Offline compatibility probe for a trusted, disposable Atlas worker checkout."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
from pathlib import Path, PurePosixPath, PureWindowsPath
from time import monotonic

SCHEMA = "atlas.worker-preflight.v1"
MAX_RESPONSE = 256_000


class Blocked(Exception):
    pass


def run(argv: list[str], root: Path, deadline: float, step: str, *, missing_ok: bool = False) -> bytes:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise Blocked(f"{step}: deadline exceeded")
    environment = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_") and k.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    environment.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", PYTHONNOUSERSITE="1")
    try:
        p = subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=environment, start_new_session=os.name != "nt")
    except OSError:
        raise Blocked(f"{step}: executable could not start") from None
    overflow = threading.Event()
    buffers = [bytearray(), bytearray()]
    def drain(stream, buffer):
        while chunk := stream.read(4096):
            if len(buffer) + len(chunk) > MAX_RESPONSE:
                overflow.set()
                break
            buffer.extend(chunk)
    readers = [threading.Thread(target=drain, args=(stream, buffer), daemon=True)
               for stream, buffer in zip((p.stdout, p.stderr), buffers, strict=True)]
    for reader in readers:
        reader.start()
    reason = None
    try:
        while p.poll() is None or any(reader.is_alive() for reader in readers):
            if overflow.is_set():
                reason = f"{step}: response exceeds {MAX_RESPONSE} bytes per stream"
                break
            if monotonic() >= deadline:
                reason = f"{step}: deadline exceeded"
                break
            overflow.wait(min(0.01, max(0, deadline - monotonic())))
        if overflow.is_set():
            reason = f"{step}: response exceeds {MAX_RESPONSE} bytes per stream"
    finally:
        if reason:
            if os.name == "nt":
                # Trusted installed executables only; terminate their child tree as well.
                subprocess.run([str(Path(os.environ["SYSTEMROOT"]) / "System32/taskkill.exe"),
                                "/PID", str(p.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=5, check=False)
            else:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGKILL)
            if p.poll() is None:
                p.kill()
        p.wait(timeout=5)
        for reader in readers:
            reader.join(timeout=1)
        if not any(reader.is_alive() for reader in readers):
            p.stdout.close()
            p.stderr.close()
    if reason:
        raise Blocked(reason)
    if p.returncode and not (missing_ok and p.returncode == 1):
        raise Blocked(f"{step}: exited {p.returncode}")
    return bytes(buffers[0])


def unlinked(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and
                getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise Blocked("Refusing a linked repository, executable or index path")
    if path.is_file() and path.stat().st_nlink != 1:
        raise Blocked("Refusing a hard-linked file")


def object_from(raw: bytes, step: str) -> dict:
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeError):
        raise Blocked(f"{step}: invalid JSON") from None
    if not isinstance(obj, dict):
        raise Blocked(f"{step}: expected a JSON object")
    return obj


def repo_path(value: str) -> str:
    src = PurePosixPath(value)
    if (not value or "\\" in value or src.is_absolute() or PureWindowsPath(value).drive
            or src.as_posix() != value or value == "." or ".." in src.parts
            or src.parts[0].casefold() in {".git", ".repomind"} or value.startswith("-")
            or any(ord(ch) < 32 for ch in value)):
        raise Blocked("Expected paths must be normalized, repository-relative POSIX paths")
    return value


def result_paths(data: dict, name: str, field: str = "path") -> set[str]:
    rows = data.get(name)
    if not isinstance(rows, list):
        raise Blocked(f"Unsupported output: missing {name}")
    return {row[field] for row in rows
            if isinstance(row, dict) and isinstance(row.get(field), str)}


def preflight(args: argparse.Namespace, report: dict) -> None:
    unlinked(Path(args.repo).absolute())
    root = Path(args.repo).resolve(strict=True)
    executable = Path(args.atlas)
    if not executable.is_absolute() or not executable.is_file() or executable.suffix.lower() in {".cmd", ".bat"}:
        raise Blocked("Provide the absolute path to the trusted Atlas executable, not a shell wrapper")
    if os.name == "nt" and executable.suffix.lower() != ".exe":
        raise Blocked("On Windows, provide the Atlas .exe")
    unlinked(executable)
    executable = executable.resolve(strict=True)
    if executable.is_relative_to(root):
        raise Blocked("Atlas executable must be installed outside the checkout")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", args.atlas_sha256):
        raise Blocked("Provide the approved Atlas executable SHA-256")
    def verify_executable():
        if hashlib.sha256(executable.read_bytes()).hexdigest() != args.atlas_sha256.lower():
            raise Blocked("Atlas executable SHA-256 does not match the approved installation")
    verify_executable()
    report["atlas_executable_sha256"] = args.atlas_sha256.lower()
    if not args.disposable:
        raise Blocked("Only run on a disposable checkout; pass --disposable to confirm")
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", args.expected_commit):
        raise Blocked("Use a full, pinned Git commit ID")
    source = repo_path(args.source)
    tests = {repo_path(path) for path in args.test}
    deadline = monotonic() + args.timeout
    git_exe = shutil.which("git", path=os.defpath if os.name != "nt" else os.environ.get("PATH"))
    if not git_exe or Path(git_exe).resolve().is_relative_to(root):
        raise Blocked("A trusted Git installation outside the checkout is required")
    git = [git_exe, "--no-optional-locks", "-c", "core.fsmonitor=false",
           "-c", f"core.hooksPath={os.devnull}"]
    def g(step: str, *argv: str) -> bytes:
        return run(git + list(argv), root, deadline, step)
    root_out = Path(os.fsdecode(g("Git checkout", "rev-parse", "--show-toplevel").rstrip(b"\r\n")))
    if root_out.resolve() != root:
        raise Blocked("Provide the Git checkout root")
    # Neutralize execution-capable Git filters before status inspects contents.
    filters = run(git + ["config", "--null", "--name-only", "--get-regexp",
                         r"^filter\..*\.(clean|process)$"], root, deadline,
                  "Git filter configuration", missing_ok=True)
    prefixes = {key.decode("utf-8").rsplit(".", 1)[0] for key in filters.split(b"\0") if key}
    for prefix in sorted(prefixes):
        git.extend(["-c", f"{prefix}.clean=", "-c", f"{prefix}.process=",
                    "-c", f"{prefix}.required=false"])
    def check_revision() -> str:
        commit = g("Git revision", "rev-parse", "--verify", "HEAD").decode("ascii").strip()
        if commit != args.expected_commit.lower():
            raise Blocked("Checkout commit does not match the pinned revision")
        if g("Git cleanliness", "status", "--porcelain=v1", "--untracked-files=no"):
            raise Blocked("Tracked files differ from the pinned commit")
        untracked = g("Git untracked files", "ls-files", "-z", "--others", "--exclude-standard")
        if any(path and not path.startswith(b".repomind/") for path in untracked.split(b"\0")):
            raise Blocked("Unexpected untracked files in the disposable checkout")
        return commit
    report["commit"] = check_revision()
    if g("Tracked index check", "ls-files", "--", ".repomind"):
        raise Blocked("Atlas index must not be tracked project data")
    for path in [source, *sorted(tests)]:
        unlinked(root / path)
        record = g("Expected file check", "ls-tree", "-z", "HEAD", "--", ":(literal)" + path)
        if not record.startswith((b"100644 blob ", b"100755 blob ")) or not (root / path).is_file():
            raise Blocked("Expected source and tests must be regular tracked files")
    index_dir = root / ".repomind"
    index = index_dir / "index.sqlite3"
    unlinked(index_dir)
    for path in (index_dir, index, *(index_dir.iterdir() if index_dir.is_dir() else [])):
        unlinked(path)
        if path.exists() and path != index_dir and not stat.S_ISREG(path.stat().st_mode):
            raise Blocked("Unexpected non-file in Atlas index directory")
    if index_dir.exists() and not index.is_file():
        raise Blocked("Refusing to initialize over an existing incomplete Atlas index")
    def atlas(step: str, *argv: str) -> bytes:
        verify_executable()
        return run([str(executable), *argv], root, deadline, step)
    version = atlas("Version", "--version").decode("utf-8").strip()
    match = re.fullmatch(r"Lehraz Atlas Free (\S+) \(formerly RepoMind\)", version)
    if not match or match[1] != args.expected_atlas_version:
        raise Blocked("Atlas executable does not report the expected version")
    report["atlas_version"] = match[1]
    # No --force, so an existing index and manual memory are not replaced.
    if index.is_file():
        atlas("Index refresh", "refresh", "-C", str(root), "--format", "json")
        report["index_action"] = "refresh"
    else:
        atlas("Index initialization", "init", str(root), "--format", "json")
        report["index_action"] = "init"
    status = object_from(atlas("Index status", "status", "-C", str(root), "--format", "json"), "Index status")
    count = status.get("indexed_files")
    if status.get("index_healthy") is not True or type(count) is not int or count < 1:
        raise Blocked("Atlas index is unhealthy or empty")
    if any(status.get(key) != 0 for key in ("changed", "deleted", "new")):
        raise Blocked("Atlas still reports pending file changes after indexing")
    report["indexed_files"] = count
    raw = atlas("Context", "context", args.task, "-C", str(root), "--level", "1",
                "--format", "json", "--budget", str(args.budget))
    context = object_from(raw, "Context")
    report["context_json_bytes"] = len(raw)
    report["source_found"] = source in result_paths(context, "relevant_files")
    impact_raw = atlas("Test impact", "test-impact", "-C", str(root),
                       "--format", "json", "--", source)
    impact = object_from(impact_raw, "Test impact")
    if impact.get("schema_version") != "repomind.test-impact.v1" or impact.get("analysis_status") != "complete":
        raise Blocked("Atlas did not return a complete, supported test-impact report")
    freshness = impact.get("freshness")
    if not isinstance(freshness, dict) or freshness.get("status") != "already_fresh":
        raise Blocked("Atlas did not report an unchanged, fresh index for test impact")
    report["test_impact_json_bytes"] = len(impact_raw)
    result_paths(impact, "existing_tests", "file")  # Validate the collection shape.
    found = {row["file"] for row in impact["existing_tests"]
             if isinstance(row, dict) and isinstance(row.get("file"), str)
             and row["file"] in tests and row.get("structurally_related") is True
             and isinstance(row.get("affected_changed_files"), list)
             and source in row["affected_changed_files"]}
    report["expected_test_count"] = len(tests)
    report["matched_test_count"] = len(found)
    check_revision()
    if not report["source_found"] or found != tests:
        raise Blocked("Expected source or tests were not found; inspect the Git fallback")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", required=True)
    p.add_argument("--atlas", required=True)
    p.add_argument("--atlas-sha256", required=True)
    p.add_argument("--expected-commit", required=True)
    p.add_argument("--expected-atlas-version", default="2.0.0b14")
    p.add_argument("--disposable", action="store_true")
    p.add_argument("--task", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--test", action="append", required=True)
    p.add_argument("--budget", type=int, default=2000)
    p.add_argument("--timeout", type=int, default=180)
    args = p.parse_args()
    report = {"schema": SCHEMA, "status": "BLOCKED", "provider_calls": 0,
              "recommended_commands_executed": False}
    started = monotonic()
    try:
        if not 256 <= args.budget <= 8000 or not 1 <= args.timeout <= 600:
            raise Blocked("Use a budget of 256Ã¢â‚¬â€œ8000 and a timeout of 1Ã¢â‚¬â€œ600 seconds")
        preflight(args, report)
        report["status"] = "PASS"
    except (Blocked, OSError, UnicodeError) as exc:
        report["reason"] = str(exc) if isinstance(exc, Blocked) else "Invalid repository path or output encoding"
    report["elapsed_ms"] = round((monotonic() - started) * 1000)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
