"""Measure static discovery on a qualified, source-only School checkout.

Never imports target code or executes recommended commands. Output stays outside
the target. The declared direct-import set is a narrow benchmark, not coverage.
"""
import argparse
import hashlib
import json
import platform
import statistics
import subprocess
import sys
from pathlib import Path
from time import perf_counter

SOURCE = "backend/app/services/fees.py"
TESTS = {"backend/tests/test_fee_integrity.py", "backend/tests/test_fee_postgres_concurrency.py"}
TASK = "Inspect amount_paid receipt_out receipt_pdf in backend/app/services/fees.py and fee integrity concurrency tests"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--atlas", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.repo.resolve()):
        parser.error("Keep evidence outside the disposable checkout")
    digest = hashlib.sha256(args.atlas.read_bytes()).hexdigest()
    report = {"platform": platform.platform(), "commit": args.commit,
              "atlas_executable_sha256": digest, "task": TASK,
              "ground_truth": {"source": SOURCE, "direct_import_tests": sorted(TESTS)},
              "provider_calls": 0, "target_code_executed": False}

    def execute(argv):
        started = perf_counter()
        result = subprocess.run(argv, cwd=args.repo, capture_output=True, check=True, timeout=180)
        return result.stdout, round((perf_counter() - started) * 1000, 3)

    probe = [sys.executable, str(Path(__file__).with_name("atlas_worker_preflight.py")),
             "--repo", str(args.repo), "--atlas", str(args.atlas), "--atlas-sha256", digest,
             "--expected-commit", args.commit, "--disposable", "--task", TASK,
             "--source", SOURCE]
    for test in sorted(TESTS):
        probe.extend(["--test", test])
    report["preflight"] = []
    for _ in range(2):
        raw, _elapsed = execute(probe)
        report["preflight"].append(json.loads(raw))
    measurements = {"atlas": [], "git": []}
    for _ in range(5):
        context_raw, context_ms = execute([str(args.atlas), "context", TASK, "-C", str(args.repo),
                                           "--level", "1", "--format", "json", "--budget", "2000"])
        impact_raw, impact_ms = execute([str(args.atlas), "test-impact", "-C", str(args.repo),
                                        "--format", "json", "--", SOURCE])
        context, impact = json.loads(context_raw), json.loads(impact_raw)
        sources = {row["path"] for row in context["relevant_files"] if row.get("purpose") == "source"}
        tests = {row["file"] for row in impact["existing_tests"]
                 if row.get("structurally_related") and SOURCE in row.get("affected_changed_files", [])}
        handoff = json.dumps({"sources": sorted(sources), "tests": sorted(tests)}, sort_keys=True).encode()
        measurements["atlas"].append({"latency_ms": context_ms + impact_ms,
            "context_ms": context_ms, "test_impact_ms": impact_ms,
            "raw_response_bytes": len(context_raw) + len(impact_raw),
            "selection_handoff_bytes": len(handoff), "sources": sorted(sources), "tests": sorted(tests)})
        source_raw, source_ms = execute(["git", "--no-optional-locks", "grep", "-l", "-F", "def amount_paid", "--", "backend/app"])
        test_raw, test_ms = execute(["git", "--no-optional-locks", "grep", "-l", "-F", "from app.services.fees", "--", "backend/tests"])
        sources = set(source_raw.decode().splitlines())
        tests = set(test_raw.decode().splitlines())
        handoff = json.dumps({"sources": sorted(sources), "tests": sorted(tests)}, sort_keys=True).encode()
        measurements["git"].append({"latency_ms": source_ms + test_ms,
            "raw_response_bytes": len(source_raw) + len(test_raw),
            "selection_handoff_bytes": len(handoff), "sources": sorted(sources), "tests": sorted(tests)})
    report["measurements"] = measurements
    report["summary"] = {}
    for name, rows in measurements.items():
        last = rows[-1]
        sources, tests = set(last["sources"]), set(last["tests"])
        report["summary"][name] = {
            "runs": len(rows),
            "median_latency_ms": statistics.median(row["latency_ms"] for row in rows),
            "raw_response_bytes": last["raw_response_bytes"],
            "selection_handoff_bytes": last["selection_handoff_bytes"],
            "source_recall": int(SOURCE in sources),
            "test_recall": len(tests & TESTS) / len(TESTS),
            "source_precision_against_declared_set": int(SOURCE in sources) / max(1, len(sources)),
            "test_precision_against_declared_set": len(tests & TESTS) / max(1, len(tests))}
    report["limitations"] = ["One prompted source and two direct-import tests; no coverage claim.",
        "Git receives exact symbol/import search terms; Atlas returns richer evidence.",
        "Wall latency includes CLI startup; byte counts are not provider token or quota savings.",
        "Five warm runs per method; cold initialization is measured separately."]
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
