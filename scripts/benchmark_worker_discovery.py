"""Fair, fixed-truth synthetic Git / persistent Atlas / hybrid evaluation."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path
from time import monotonic

try:
    from .atlas_worker_discovery import (
        CLIAtlas,
        DiscoveryWorker,
        MCPAtlas,
        Request,
        eligible_navigation,
        encode,
    )
except ImportError:
    from atlas_worker_discovery import (
        CLIAtlas,
        DiscoveryWorker,
        MCPAtlas,
        Request,
        eligible_navigation,
        encode,
    )


def git(root, *args):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_AUTHOR_DATE="2026-12-14T00:00:00Z", GIT_COMMITTER_DATE="2026-12-14T00:00:00Z")
    return subprocess.check_output(["git", "-c", "core.hooksPath="+os.devnull, *args], cwd=root, env=env, text=True)


def accuracy(selected, expected):
    return {"precision": len(selected & expected)/max(1,len(selected)) if expected else None,
            "recall": len(selected & expected)/len(expected) if expected else None,
            "matched": len(selected & expected), "selected": len(selected), "expected": len(expected)}


async def evaluate(args):
    fixtures = Path(__file__).resolve().parents[1] / "tests/fixtures/worker_discovery"
    truth = json.loads((fixtures/"expected.json").read_text())
    # Freeze the declared oracle before starting any adapter or method.
    oracle_digest = hashlib.sha256(encode(truth)).hexdigest()
    assert len(truth["tasks"]) >= 10
    for task in truth["tasks"]:
        assert all((fixtures/task["repository"]/path).is_file() for path in task["sources"]+task["tests"])
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    raw = output.parent / (output.stem+"-raw")
    raw.mkdir(exist_ok=True)
    launcher = Path(args.atlas).resolve()
    launcher_digest = hashlib.sha256(launcher.read_bytes()).hexdigest()
    backends, workers, roots, commits, initialization = {}, {}, {}, {}, {}
    sessions = {route:MCPAtlas(launcher, launcher_digest) for route in ("atlas","hybrid")}
    rows = []
    with tempfile.TemporaryDirectory(prefix="atlas-discovery-bench-") as workspace:
        for name in sorted({t["repository"] for t in truth["tasks"]}):
            root = Path(workspace) / name
            shutil.copytree(fixtures/name, root)
            git(root, "init", "-q")
            for key,value in (("user.name","Synthetic Discovery"),("user.email","fixture@example.invalid"),
                              ("commit.gpgSign","false"),("core.autocrlf","false")):
                git(root, "config", key, value)
            git(root, "add", ".")
            git(root, "commit", "-qm", "Fixed synthetic discovery source")
            roots[name], commits[name] = root, git(root, "rev-parse", "HEAD").strip()
            start = monotonic()
            result = subprocess.run([str(launcher), "init", str(root), "--format", "json"],
                                    capture_output=True, check=True, timeout=120)
            initialization[name] = {"ms": round((monotonic()-start)*1000,3),
                                    "report": json.loads(result.stdout)}
            for route in ("git", "atlas", "hybrid"):
                backend = sessions.get(route)
                backends[(name,route)] = backend
                workers[(name,route)] = DiscoveryWorker(backend)
        start_batch = monotonic()
        try:
            for trial in range(args.trials):
                for task in truth["tasks"]:
                    routes = ["git", "atlas", "hybrid"]
                    routes = routes[trial%3:] + routes[:trial%3]
                    for route in routes:
                        repo = task["repository"]
                        worker = workers[(repo,route)]
                        scope = ("app/", "tests/", "config/") if repo == "shop" else ("lab/", "tests/", "config/")
                        request = Request(str(roots[repo]), commits[repo], task["task"], scope,
                                          budget=args.budget, deadline_seconds=90)
                        handoff = await worker.discover(request, route=route, evidence_dir=raw/repo/route)
                        navigation = eligible_navigation(handoff)
                        sources = {row["path"] for row in handoff.get("sources",[])}
                        tests = {row["path"] for row in handoff.get("tests",[])}
                        edges = {(r["source"],r["target"],r["kind"]) for r in handoff.get("relationships",[])}
                        expected_edges = {(r["source"],r["target"],r["kind"]) for r in task["relationships"]}
                        rows.append({"task_id": task["id"], "category": task["category"], "trial": trial,
                            "requested_route": route, "used_route": handoff.get("route"), "status": handoff["status"],
                            **worker.metrics, "normalized_handoff_bytes": len(encode(navigation)),
                            "normalized_estimated_tokens": math.ceil(len(encode(navigation))/4),
                            "source_accuracy": accuracy(sources,set(task["sources"])),
                            "test_accuracy": accuracy(tests,set(task["tests"])),
                            "relationship_accuracy": accuracy(edges,expected_edges),
                            "useful_relationships": sorted(edges & expected_edges),
                            "sources": sorted(sources), "tests": sorted(tests), "relationships": sorted(edges),
                            "freshness": handoff.get("freshness"), "truncated": handoff.get("truncated"),
                            "unsupported": handoff.get("unsupported"), "handoff": handoff})
            batch_ms = round((monotonic()-start_batch)*1000,3)
            startup = {route:b.starts for route,b in sessions.items()}
            cli_rows = []
            if args.compare_cli:
                backend = CLIAtlas(launcher, launcher_digest)
                worker = DiscoveryWorker(backend)
                for task in truth["tasks"][:3]:
                    repo = task["repository"]
                    req = Request(str(roots[repo]), commits[repo], task["task"], ("app/","tests/","config/"),
                                  budget=args.budget, deadline_seconds=120)
                    handoff = await worker.discover(req, route="atlas", evidence_dir=raw/"cli")
                    cli_rows.append({"task_id": task["id"], "status": handoff["status"],
                                     **worker.metrics, "normalized_handoff_bytes": len(encode(eligible_navigation(handoff)))})
        finally:
            for backend in reversed(list(sessions.values())):
                await backend.__aexit__(None,None,None)
        assert oracle_digest == hashlib.sha256(encode(json.loads((fixtures/"expected.json").read_text()))).hexdigest()
        summaries = {}
        for route in ("git","atlas","hybrid"):
            group = [r for r in rows if r["requested_route"] == route]
            summaries[route] = {"requests": len(group), "blocked": sum(r["status"]=="BLOCKED" for r in group),
                "median_total_ms": statistics.median(r["elapsed_ms"] for r in group),
                "sum_total_ms": sum(r["elapsed_ms"] for r in group),
                "median_normalized_bytes": statistics.median(r["normalized_handoff_bytes"] for r in group),
                "mean_source_precision": statistics.mean(r["source_accuracy"]["precision"] for r in group),
                "mean_source_recall": statistics.mean(r["source_accuracy"]["recall"] for r in group),
                "mean_test_precision": statistics.mean(r["test_accuracy"]["precision"] for r in group),
                "mean_test_recall": statistics.mean(r["test_accuracy"]["recall"] for r in group),
                "useful_relationship_matches": sum(r["relationship_accuracy"]["matched"] for r in group),
                "provider_input_tokens": None}
        # Equivalent evidence projection: identical common paths/edges, not unequal raw JSON.
        common = []
        for task in truth["tasks"]:
            group = [r for r in rows if r["task_id"]==task["id"] and r["trial"]==0]
            sources = set.intersection(*(set(r["sources"]) for r in group))
            tests = set.intersection(*(set(r["tests"]) for r in group))
            edges = set.intersection(*(set(tuple(e) for e in r["relationships"]) for r in group))
            payload = {"sources": sorted(sources), "tests": sorted(tests), "relationships": sorted(edges)}
            common.append({"task_id": task["id"], "identical_for_all_methods_bytes": len(encode(payload)), "payload":payload})
        report = {"schema":"atlas.worker-discovery-evaluation.v1", "expected_evidence_sha256":oracle_digest,
            "expected_evidence_method":truth["method"], "tasks":truth["tasks"], "commits": commits,
            "atlas_version":"2.0.0b14", "launcher_sha256":launcher_digest, "trials":args.trials,
            "index_initialization":initialization, "batch_elapsed_ms":batch_ms,
            "persistent_server_starts":startup, "summary":summaries, "rows":rows,
            "cli_comparison":cli_rows, "common_evidence_projection":common,
            "limitations":["Static synthetic tasks, not production/human workflow or coverage.",
                "Same normalized schema; different retrieved content is not equivalent evidence.",
                "Common-evidence projection is byte-identical across all three methods; no byte savings claimed there.",
                "Elapsed request time includes Git validation, local evidence writes and any lazy session startup.",
                "Index setup is separate; all methods use unchanged source. Trials rotate method order.",
                "Token estimates use UTF-8 bytes/4; no authorized provider transport, actual input tokens are null."]}
        output.write_bytes(json.dumps(report, indent=2).encode()+b"\n")
        print(json.dumps({"summary":summaries,"persistent_starts":startup,"cli_comparison":cli_rows},indent=2))
        if any(r["status"] == "BLOCKED" for r in rows):
            raise SystemExit("Discovery blocked; retain results for diagnosis")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--trials", type=int, choices=range(1,6), default=3)
    parser.add_argument("--budget", type=int, default=2000)
    parser.add_argument("--compare-cli", action="store_true")
    asyncio.run(evaluate(parser.parse_args()))


if __name__ == "__main__":
    main()
