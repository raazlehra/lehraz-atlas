"""Feature contracts for scoped task discovery; no expected files in the request."""
import asyncio
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from scripts.atlas_worker_discovery import (
    Blocked,
    DiscoveryWorker,
    MCPAtlas,
    Request,
    encode,
    request_from_context,
    shadow_context,
)

FIXTURES = Path(__file__).parent / "fixtures/worker_discovery"


def git(root, *args):
    return subprocess.check_output(["git", "-c", "core.hooksPath="+os.devnull, *args],
                                   cwd=root, text=True,
                                   env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")})


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(FIXTURES / "shop", root)
    git(root, "init", "-q")
    git(root, "config", "user.name", "Synthetic Discovery")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "config", "commit.gpgSign", "false")
    git(root, "config", "core.autocrlf", "false")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Fixed synthetic discovery source")
    return root, git(root, "rev-parse", "HEAD").strip()


def request(checkout, **kwargs):
    root, commit = checkout
    return Request(str(root), commit, "Find login credentials session verification",
                   ("app/", "tests/", "config/"), **kwargs)


class FakeAtlas:
    def __init__(self, fail=False, delay=0):
        self.calls = []
        self.fail = fail
        self.delay = delay

    def verify(self, root):
        pass

    async def call(self, tool, arguments):
        self.calls.append(tool)
        if self.delay:
            await asyncio.sleep(self.delay)
        if tool == "status":
            return {"initialized": True, "index_health": "ok"}
        if self.fail:
            raise Blocked("Synthetic Atlas failure")
        if tool == "context":
            return {"context": {"relevant_files": [{"path": p} for p in
                ("app/auth/login.py", "app/auth/tokens.py", "app/api/auth.py", "tests/test_auth.py")],
                "budget": {"truncated": False}}, "freshness": {"status": "already_fresh"},
                "retrieval_confidence": "high"}
        if tool == "dependencies":
            return {"dependencies": [{"file": "app/auth/tokens.py", "type": "imports"},
                                      {"file": "../private.py", "type": "imports"}]}
        if tool == "symbol":
            return {"matches": [], "ambiguous": False}
        if tool == "callers":
            return {"callers": [{"file": "app/api/auth.py", "relationship": "calls"}]}
        if tool == "impact":
            return {"direct_dependents": [], "tests_likely_affected": [{"file": "tests/test_auth.py"}]}
        if tool == "test_impact":
            return {"existing_tests": [{"file": "tests/test_auth.py"}], "analysis_status": "complete",
                    "freshness": {"status": "already_fresh"}}
        raise AssertionError(tool)


def discover(checkout, tmp_path, *, backend=None, route="git", **kwargs):
    worker = DiscoveryWorker(backend)
    result = asyncio.run(worker.discover(request(checkout, **kwargs), route=route,
                                        evidence_dir=tmp_path / "evidence"))
    return worker, result


def test_unknown_file_discovery_needs_no_expected_paths(checkout, tmp_path):
    worker, result = discover(checkout, tmp_path)
    assert result["status"] == "PASS"
    assert "app/auth/login.py" in {row["path"] for row in result["sources"]}
    assert result["symbols"] and result["relationships"]
    assert worker.metrics["provider_input_tokens"] is None
    assert len(encode(result)) <= 8000


def test_standalone_cli_accepts_the_six_field_request(checkout, tmp_path):
    req = request(checkout)
    request_path = tmp_path/"approved-request.json"
    request_path.write_text(json.dumps({"repository":req.repository,"commit":req.commit,
        "task":req.task,"allowed_scope":list(req.allowed_scope),"budget":req.budget,
        "deadline_seconds":req.deadline_seconds}))
    script = Path(__file__).resolve().parents[1]/"scripts/atlas_worker_discovery.py"
    response = subprocess.run([sys.executable,str(script),"--request",str(request_path),
        "--route","git","--evidence-dir",str(tmp_path/"raw")], capture_output=True,text=True,timeout=30)
    assert response.returncode == 0, response.stdout+response.stderr
    result = json.loads(response.stdout)
    assert result["schema"] == "atlas.worker-discovery.v1" and result["status"] == "PASS"
    assert len(response.stdout.splitlines()) == 1
    assert result["sources"] and result["binding"]["commit"] == req.commit


def test_mcp_scope_applies_to_files_symbols_relationships_and_tests(checkout, tmp_path):
    root, commit = checkout
    req = Request(str(root), commit, "Trace authentication", ("app/auth/", "tests/"))
    backend = FakeAtlas()
    worker = DiscoveryWorker(backend)
    result = asyncio.run(worker.discover(req, route="atlas", evidence_dir=tmp_path/"evidence"))
    payload = encode(result).decode()
    assert result["status"] == "PASS"
    assert "app/api/" not in payload and "private.py" not in payload
    assert "refresh" not in backend.calls
    assert "dependencies" in backend.calls and "callers" in backend.calls
    assert len(result["relationships"]) == len({(r["source"],r["target"],r["kind"]) for r in result["relationships"]})


def test_atlas_failure_preserves_authoritative_git_fallback(checkout, tmp_path):
    _, result = discover(checkout, tmp_path, backend=FakeAtlas(fail=True), route="atlas")
    assert result["status"] == "FALLBACK" and result["route"] == "git"
    assert result["sources"] and result["unsupported"]


def test_hybrid_known_file_avoids_atlas_startup(checkout, tmp_path):
    root, commit = checkout
    backend = FakeAtlas()
    req = Request(str(root), commit, "Locate verify_session in app/auth/tokens.py", ("app/", "tests/"))
    worker = DiscoveryWorker(backend)
    result = asyncio.run(worker.discover(req, evidence_dir=tmp_path/"evidence"))
    assert result["status"] == "PASS" and result["route"] == "git"
    assert not backend.calls


def test_small_budget_sets_truncation_and_caps_actual_handoff(checkout, tmp_path):
    _, result = discover(checkout, tmp_path, backend=FakeAtlas(), route="atlas", budget=256)
    assert len(encode(result)) <= 1024
    assert "handoff_budget" in result["truncated"]


@pytest.mark.parametrize("invalid", ["../", "app/../tests/", "/app/", "app\\", ".git/"])
def test_scope_traversal_is_blocked(checkout, tmp_path, invalid):
    root, commit = checkout
    req = Request(str(root), commit, "Find login", (invalid,))
    result = asyncio.run(DiscoveryWorker().discover(req, route="git", evidence_dir=tmp_path/"evidence"))
    assert result["status"] == "BLOCKED"


def test_pinned_and_clean_checkout_required(checkout, tmp_path):
    root, commit = checkout
    req = Request(str(root), "0"*40, "Find login", ("app/",))
    assert asyncio.run(DiscoveryWorker().discover(req, route="git", evidence_dir=tmp_path/"evidence"))["status"] == "BLOCKED"
    (root/"app/auth/login.py").write_text("# tracked change\n")
    _, result = discover(checkout, tmp_path)
    assert result["status"] == "BLOCKED"


def test_deadline_is_not_bypassed_for_fallback(checkout, tmp_path):
    worker, result = discover(checkout, tmp_path, backend=FakeAtlas(delay=2), route="atlas", deadline_seconds=0.5)
    assert result["status"] == "BLOCKED"
    assert "deadline" in result["reason"].lower() or result["reason"] == "TimeoutError"
    # Work stops at the deadline; the reused preflight runner permits bounded process cleanup.
    assert worker.metrics["elapsed_ms"] < 7500
    assert not any('"tool":"git_grep"' in p.read_text() for p in (tmp_path/"evidence").rglob("q*.json"))


def test_raw_evidence_is_local_and_excluded_from_handoff(checkout, tmp_path):
    worker, result = discover(checkout, tmp_path, backend=FakeAtlas(), route="atlas")
    files = list((tmp_path/"evidence").rglob("*.json"))
    assert len(files) > 4
    assert "relevant_files" not in encode(result).decode()
    assert result["provenance"]["local_evidence_manifest_sha256"]
    assert worker.metrics["raw_response_bytes"] > len(encode(result))
    bad = asyncio.run(DiscoveryWorker().discover(request(checkout), route="git", evidence_dir=checkout[0]/"logs"))
    assert bad["status"] == "BLOCKED"


@dataclass(frozen=True)
class EligibleDiscovery:
    text: str


class OwnerPolicy:
    def inventory(self, paths):
        return list(paths)


def test_shadow_eligible_discovery_preserves_all_approval_fields(checkout, tmp_path):
    _, result = discover(checkout, tmp_path)
    context = {"worktree_path": str(checkout[0]), "commit_sha": checkout[1],
               "provider_disclosure_paths": ["app/", "tests/", "config/"], "protected_paths": [],
               "worker_lease": "synthetic-lease", "quota_reservation": 42,
               "review_gates": ["code", "security"], "signature": "synthetic-proof",
               "selected_tracked_source": {"exact": "unchanged"}}
    original = copy.deepcopy(context)
    output = shadow_context(context, result, EligibleDiscovery, policy=OwnerPolicy())
    assert context == original
    assert {k:v for k,v in output.items() if k != "discovery"} == original
    assert json.loads(output["discovery"].text)["schema"] == "atlas.worker-navigation.v1"
    assert checkout[1] not in output["discovery"].text
    assert '"blob"' not in output["discovery"].text and '"binding"' not in output["discovery"].text
    context["protected_paths"] = ["app/"]
    with pytest.raises(Blocked):
        shadow_context(context, result, EligibleDiscovery, policy=OwnerPolicy())


def test_shadow_must_obey_existing_owner_policy(checkout, tmp_path):
    _, result = discover(checkout, tmp_path)
    context = {"worktree_path": str(checkout[0]), "commit_sha": checkout[1],
               "provider_disclosure_paths": ["app/", "tests/", "config/"], "protected_paths": []}
    class DenyAll:
        def inventory(self, paths):
            return []
    with pytest.raises(Blocked, match="owner disclosure policy"):
        shadow_context(context, result, EligibleDiscovery, policy=DenyAll())


def test_loop_request_preserves_protected_scope_and_controller_deadline(checkout, tmp_path):
    from time import monotonic
    context = {"worktree_path": str(checkout[0]), "commit_sha": checkout[1],
               "provider_disclosure_paths": ["app/", "tests/"], "protected_paths": ["app/auth/"],
               "controller_deadline": monotonic()+30}
    req = request_from_context(context, "Find login and inventory reservation", deadline_seconds=60)
    assert req.deadline_seconds <= 30 and req.protected_scope == ("app/auth/",)
    result = asyncio.run(DiscoveryWorker().discover(req, route="git", evidence_dir=tmp_path/"raw"))
    assert "app/auth/" not in encode(result).decode().replace('"app/auth/"', '')
    assert all(not r["path"].startswith("app/auth/") for r in result["sources"])
    context["controller_deadline"] = monotonic()-1
    with pytest.raises(Blocked, match="deadline"):
        request_from_context(context, "Find login")


@pytest.mark.skipif(not os.environ.get("ATLAS_EXE"), reason="Requires approved installed b14")
def test_real_b14_mcp_session_and_fresh_index_are_reused(checkout, tmp_path):
    executable = os.environ["ATLAS_EXE"]
    backend = MCPAtlas(executable, hashlib.sha256(Path(executable).read_bytes()).hexdigest())
    async def scenario():
        async with backend:
            worker = DiscoveryWorker(backend)
            first = await worker.discover(request(checkout), route="atlas", evidence_dir=tmp_path/"raw")
            second = await worker.discover(request(checkout), route="atlas", evidence_dir=tmp_path/"raw")
            return first, second
    first, second = asyncio.run(scenario())
    assert first["status"] == second["status"] == "PASS"
    assert backend.starts == 1
    assert second["freshness"] == "already_fresh"
