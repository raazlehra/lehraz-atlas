# mypy: ignore-errors
"""Standalone scoped discovery using trusted b14, with authoritative Git fallback.

No target code or recommended command is executed. Own one MCPAtlas across requests
to reuse its stdio session. Raw responses stay in a caller-owned local evidence dir.
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import copy
import hashlib
import json
import math
import os
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from uuid import uuid4

try:
    from .worker_preflight import Blocked, object_from, repo_path, run, unlinked
except ImportError:
    from repomind.worker_preflight import Blocked, object_from, repo_path, run, unlinked

SCHEMA = "atlas.worker-discovery.v1"
VERSION = "2.0.0b14"
APPROVED_ATLAS_VERSIONS = frozenset({"2.0.0b14", "2.0.0b15"})
MAX_RAW = 1_000_000
STOP = frozenset(["a", "an", "the", "to", "of", "for", "in", "on", "and", "or", "with", "find", "locate", "trace", "change", "assess", "plan", "tests", "test", "affected", "by", "logic", "behavior", "changes", "inspect", "review", "through", "from", "how", "where", "is", "are"])


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def terms(task):
    return list(dict.fromkeys(w.lower() for w in re.findall(r"[A-Za-z_][A-Za-z_0-9]*", task)
                              if len(w) > 2 and w.lower() not in STOP))[:12]


def scope_rule(value):
    if value == ".":
        return value
    return repo_path(value.rstrip("/")) + ("/" if value.endswith("/") else "")


def permits(path, rules):
    return any(rule == "." or path == rule or rule.endswith("/") and path.startswith(rule)
               for rule in rules)


def is_test(path, root=None):
    from repomind.scanner import is_executable_test_path

    return is_executable_test_path(str(path), root=root)


@dataclass(frozen=True)
class Request:
    repository: str
    commit: str
    task: str
    allowed_scope: tuple[str, ...]
    budget: int = 2000
    deadline_seconds: float = 60
    protected_scope: tuple[str, ...] = ()

    def validate(self):
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", self.commit):
            raise Blocked("A full approved commit is required")
        if not self.task.strip() or len(self.task) > 4000:
            raise Blocked("Use a nonempty task of at most 4000 characters")
        if not self.allowed_scope or len(self.allowed_scope) > 32:
            raise Blocked("Provide an explicit approved source scope")
        for rule in (*self.allowed_scope, *self.protected_scope):
            if scope_rule(rule) != rule:
                raise Blocked("Scope rules must be normalized files or directory prefixes")
        if not 256 <= self.budget <= 8000 or not 0 < self.deadline_seconds <= 600:
            raise Blocked("Invalid context budget or execution deadline")


class MCPAtlas:
    """Lazy, persistent local stdio session to the approved installed b14 launcher."""

    def __init__(self, executable, sha256):
        self.executable = Path(executable)
        self.sha256 = sha256
        self.client = None
        self.starts = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close(*exc)

    async def close(self, *exc):
        client, self.client = self.client, None
        if client is not None:
            await client.__aexit__(*(exc or (None, None, None)))

    def verify(self, root):
        path = self.executable
        if not path.is_absolute() or not path.is_file() or path.resolve().is_relative_to(root):
            raise Blocked("Use an approved Atlas installation outside the repository")
        unlinked(path)
        if path.suffix.lower() in {".cmd", ".bat"} or os.name == "nt" and path.suffix.lower() != ".exe":
            raise Blocked("Shell wrappers are not supported")
        if not re.fullmatch(r"[a-f0-9]{64}", self.sha256) or hashlib.sha256(path.read_bytes()).hexdigest() != self.sha256:
            raise Blocked("Atlas launcher does not match its approved SHA-256")

    async def call(self, tool, arguments):
        if self.client is None:
            from mcp import Client
            from mcp.client.stdio import StdioServerParameters
            environment = {k: v for k, v in os.environ.items()
                           if not k.upper().startswith("GIT_") and k.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
            environment["PYTHONNOUSERSITE"] = "1"
            client = Client(StdioServerParameters(command=str(self.executable), args=["mcp"],
                            env=environment), mode="legacy", read_timeout_seconds=60)
            # The SDK unwinds a failed __aenter__; never publish a partial client.
            try:
                await client.__aenter__()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                raise Blocked("Atlas initialization failed") from exc
            self.starts += 1
            try:
                if getattr(client.server_info, "version", None) not in APPROVED_ATLAS_VERSIONS:
                    raise Blocked("Unsupported installed Atlas version")
            except BaseException:
                with suppress(Exception):
                    await client.__aexit__(None, None, None)
                raise
            self.client = client
        try:
            result = await self.client.call_tool("atlas_" + tool, arguments)
            if result.is_error or not isinstance(result.structured_content, dict):
                raise Blocked("Atlas tool returned an unsupported/error result")
            if "error" in result.structured_content:
                raise Blocked("Atlas analysis is unavailable")
            return result.structured_content
        except BaseException as exc:
            # Close in the same task that entered the SDK's AnyIO context.
            # Clearing first prevents reuse even if cancellation/cleanup fails.
            with suppress(Exception):
                await self.close()
            if isinstance(exc, asyncio.CancelledError | Blocked):
                raise
            raise Blocked("Atlas session failed and was invalidated") from exc



class CLIAtlas(MCPAtlas):
    """Measured alternative; each query starts the same installed CLI."""

    async def call(self, tool, arguments):
        root = Path(arguments["repository"])
        command = tool.replace("_", "-")
        argv = [str(self.executable), command]
        if tool == "context":
            argv += [arguments["task"], "--level", "1", "--budget", str(arguments["budget"])]
        elif tool in {"dependencies", "impact", "callers", "symbol"}:
            argv += [arguments.get("target", arguments.get("symbol"))]
        argv += ["-C", str(root), "--format", "json"]
        if tool == "test_impact":
            argv += ["--", *arguments["changed_files"]]
        self.starts += 1
        raw = await asyncio.to_thread(run, argv, root, self.deadline, "Atlas CLI")
        return object_from(raw, "Atlas CLI")


class DiscoveryWorker:
    def __init__(self, atlas=None):
        self.atlas = atlas
        self.metrics = {}
        self.evidence = []

    async def discover(self, request, *, route="hybrid", evidence_dir):
        started = monotonic()
        self.metrics = {"atlas_calls": 0, "raw_response_bytes": 0, "provider_input_tokens": None}
        self.evidence = []
        self.directory = None
        result = {"schema": SCHEMA, "status": "BLOCKED", "sources": [], "symbols": [],
                  "relationships": [], "tests": [], "components": [], "unsupported": [],
                  "truncated": [], "confidence": "unavailable", "freshness": "unverified",
                  "advisory_only": True}
        try:
            request.validate()
            if route not in {"git", "atlas", "hybrid"}:
                raise Blocked("Unsupported routing policy")
            self.deadline = started + request.deadline_seconds
            self.request = request
            unlinked(Path(request.repository).absolute())
            self.root = Path(request.repository).resolve(strict=True)
            evidence_root = Path(evidence_dir).resolve()
            if evidence_root.is_relative_to(self.root):
                raise Blocked("Keep raw evidence outside the target checkout")
            unlinked(evidence_root)
            self.directory = evidence_root / uuid4().hex
            self.directory.mkdir(parents=True)
            self.git_exe = shutil.which("git")
            if not self.git_exe or Path(self.git_exe).resolve().is_relative_to(self.root):
                raise Blocked("A trusted external Git installation is required")
            self.git_flags = ["--no-optional-locks", "-c", "core.fsmonitor=false",
                              "-c", f"core.hooksPath={os.devnull}"]
            filters = self.g("config", "--null", "--name-only", "--get-regexp",
                             r"^filter\..*\.(clean|process)$", missing_ok=True)
            for prefix in sorted({k.decode().rsplit(".",1)[0] for k in filters.split(b"\0") if k}):
                self.git_flags += ["-c", f"{prefix}.clean=", "-c", f"{prefix}.process=", "-c", f"{prefix}.required=false"]
            self.check_git()
            self.tracked = {}
            for record in self.g("ls-tree", "-rz", request.commit).split(b"\0"):
                if not record:
                    continue
                metadata, name = record.split(b"\t", 1)
                mode, kind, blob = metadata.decode().split()
                path = name.decode("utf-8")
                if kind == "blob" and mode in {"100644", "100755"} and permits(path, request.allowed_scope) and not permits(path, request.protected_scope):
                    if path.split("/")[0].casefold() in {".git", ".repomind"} or Path(path).name.startswith(".env"):
                        continue
                    repo_path(path)
                    self.tracked[path] = blob
            self.record("git_inventory", {"commit": request.commit}, self.tracked)
            if not self.tracked:
                raise Blocked("Approved scope contains no regular tracked source")
            selected = []
            hinted = [p for p in re.findall(r"[\w./-]+\.(?:py|ts|tsx|js|go|kt|kts|java|cs|csproj|sln|slnx|xml|json|toml|yaml|yml)", request.task)
                      if p in self.tracked and not is_test(p, root=self.root)]
            simple = len(hinted) == 1 and bool(re.search(r"\b(locate|find|lookup|show)\b", request.task, re.I)) and not re.search(r"\b(trace|impact|flow|dependencies|tests)\b", request.task, re.I)
            used = "git" if route == "git" or route == "hybrid" and simple else "atlas"
            result.update(binding={"repository": str(self.root), "commit": request.commit,
                                   "allowed_scope": list(request.allowed_scope),
                                   "protected_scope": list(request.protected_scope)}, route=used)
            context = {}
            if used == "atlas":
                try:
                    if self.atlas is None:
                        raise Blocked("No approved Atlas installation configured")
                    self.atlas.verify(self.root)
                    index_dir = self.root / ".repomind"
                    for path in (index_dir, *(index_dir.iterdir() if index_dir.is_dir() and not index_dir.is_symlink() else [])):
                        unlinked(path)
                    status = await self.query("status")
                    initialized = status.get("initialized", status.get("index_healthy", False))
                    if initialized and status.get("index_health", "ok") != "ok":
                        raise Blocked("Atlas index is unhealthy")
                    if not initialized:
                        if index_dir.exists():
                            raise Blocked("Existing incomplete Atlas index")
                        run([str(self.atlas.executable), "init", str(self.root), "--format", "json"],
                            self.root, self.deadline, "Index initialization")
                    # Context refreshes stale saved changes itself. No explicit refresh on fresh indexes.
                    raw = await self.query("context", task=request.task, budget=request.budget, level=1)
                    context = raw.get("context", raw)
                    if not isinstance(context.get("relevant_files"), list):
                        raise Blocked("Unsupported Atlas context schema")
                    if any(not isinstance(row, dict) or not isinstance(row.get("path"), str) for row in context["relevant_files"]):
                        raise Blocked("Unsupported Atlas file collection")
                    result["freshness"] = raw.get("freshness", {}).get("status", "checked_by_status")
                    result["confidence"] = raw.get("retrieval_confidence", "unreported")
                    if context.get("budget", {}).get("truncated"):
                        result["truncated"].append("atlas_context_budget")
                    selected = [row["path"] for row in context["relevant_files"]
                                if row.get("path") in self.tracked]
                except (Blocked, OSError, TimeoutError, ValueError) as exc:
                    result["status"] = "FALLBACK"
                    result["unsupported"].append("atlas_unavailable:"+type(exc).__name__)
                    used = "git"
            if used == "git" or route == "hybrid":
                lexical = self.git_candidates(request.task)
                selected = list(dict.fromkeys([*hinted, *lexical, *selected]))
            selected = list(dict.fromkeys(selected))
            all_sources = [p for p in selected if not is_test(p, root=self.root)]
            all_tests = [p for p in selected if is_test(p, root=self.root)]
            if len(all_sources) > 6 or len(all_tests) > 6:
                result["truncated"].append("candidate_selection_limit")
            sources, tests = all_sources[:6], all_tests[:6]
            self.symbols = []
            self.relationships = []
            for path in sources:
                self.read_structure(path, result)
            if used == "atlas" and sources:
                if len(sources) > 2:
                    result["truncated"].append("selective_deeper_queries")
                try:
                    for path in sources[:2]:
                        deps = await self.query("dependencies", target=path)
                        for row in deps.get("dependencies", []):
                            self.edge(path, row.get("file"), row.get("type", "dependency"), "atlas_dependencies")
                    symbol = next((s for s in self.symbols if set(terms(request.task)) & set(terms(s["name"]))),
                                  self.symbols[0] if self.symbols else None)
                    if symbol:
                        details = await self.query("symbol", symbol=symbol["name"])
                        for row in details.get("matches", []):
                            if row.get("file") in self.tracked:
                                self.symbols.append({"file": row["file"], "name": str(row.get("name", ""))[:120],
                                                     "line": str(row.get("lines", ""))[:20], "via": "atlas_symbol"})
                        if details.get("ambiguous"):
                            result["unsupported"].append("ambiguous_symbol_callers")
                        else:
                            callers = await self.query("callers", symbol=symbol["name"])
                            for row in callers.get("callers", []):
                                self.edge(row.get("file"), symbol["file"], row.get("relationship", "calls"), "atlas_callers")
                    impact = await self.query("impact", target=sources[0])
                    for row in impact.get("direct_dependents", []):
                        self.edge(row.get("file"), sources[0], row.get("relationship", "dependency"), "atlas_impact")
                    tests += [row["file"] for row in impact.get("tests_likely_affected", []) if row.get("file") in self.tracked]
                    impact_tests = await self.query("test_impact", changed_files=sources[:2], max_output_bytes=80_000)
                    tests += [row["file"] for row in impact_tests.get("existing_tests", []) if row.get("file") in self.tracked]
                    if impact_tests.get("analysis_status") != "complete" or (impact_tests.get("capabilities") or {}).get("dependency_graph_supported") is False:
                        result["truncated"].append("test_impact_incomplete")
                    result["freshness"] = impact_tests.get("freshness", {}).get("status", result["freshness"])
                except (Blocked, OSError, TimeoutError, ValueError) as exc:
                    result["unsupported"].append("deeper_analysis:"+type(exc).__name__)
            self.check_git()
            result["sources"] = [{"path": p, "blob": self.tracked[p]} for p in sources]
            result["tests"] = [{"path": p, "blob": self.tracked[p]} for p in dict.fromkeys(tests) if p in self.tracked and is_test(p, root=self.root)][:8]
            symbols = list({(s["file"],s["name"]): s for s in self.symbols}.values())
            relationships = list({(r["source"],r["target"],r["kind"]): r for r in self.relationships}.values())
            if len(symbols) > 12 or len(relationships) > 24 or len(set(tests)) > 8:
                result["truncated"].append("detail_selection_limit")
            result["symbols"], result["relationships"] = symbols[:12], relationships[:24]
            impacted_paths = [*sources, *(r["source"] for r in relationships), *(r["target"] for r in relationships)]
            result["components"] = list(dict.fromkeys(str(Path(p).parent).replace("\\", "/") for p in impacted_paths))[:12]
            result["route"] = used
            if used == "git":
                result["freshness"] = "pinned_git_verified"
                result["confidence"] = "lexical_structural_only"
            if not sources:
                raise Blocked("No relevant source found in approved scope")
            if result["status"] != "FALLBACK":
                result["status"] = "PASS"
            if result["unsupported"] or result["truncated"]:
                result["confidence"] = "partial"
            result["provenance"] = {"source_of_truth": "pinned_git",
                                    "local_evidence_manifest_sha256": hashlib.sha256(encode(self.evidence)).hexdigest()}
        except (Blocked, OSError, UnicodeError, TimeoutError, ValueError) as exc:
            result.update(status="BLOCKED", reason=str(exc) if isinstance(exc, Blocked) else type(exc).__name__)
            for key in ("sources", "symbols", "relationships", "tests", "components"):
                result[key] = []
        self.fit(result, request.budget)
        if self.directory is not None:
            (self.directory/"manifest.json").write_bytes(encode(self.evidence))
        self.metrics.update(elapsed_ms=round((monotonic()-started)*1000,3), handoff_bytes=len(encode(result)),
                            estimated_context_tokens=math.ceil(len(encode(result))/4),
                            token_estimation="UTF-8 bytes/4 heuristic, not provider usage")
        if self.directory is not None:
            (self.directory/"handoff.json").write_bytes(encode(result))
            (self.directory/"metrics.json").write_bytes(encode(self.metrics))
        return result

    def g(self, *args, missing_ok=False):
        return run([self.git_exe, *self.git_flags, *args], self.root, self.deadline,
                   "Git discovery", missing_ok=missing_ok)

    def check_git(self):
        if Path(os.fsdecode(self.g("rev-parse", "--show-toplevel")).strip()).resolve() != self.root:
            raise Blocked("Use the approved checkout root")
        if self.g("rev-parse", "HEAD").decode().strip() != self.request.commit:
            raise Blocked("Pinned revision mismatch")
        if self.g("status", "--porcelain=v1", "--untracked-files=no"):
            raise Blocked("Approved checkout has tracked or staged edits")
        if self.g("ls-files", "--", ".repomind"):
            raise Blocked("Refusing a tracked Atlas index")
        if any(p and not p.startswith(b".repomind/") for p in self.g("ls-files", "-z", "--others", "--exclude-standard").split(b"\0")):
            raise Blocked("Unexpected untracked files")

    def record(self, tool, arguments, result):
        raw = encode({"tool": tool, "arguments": arguments, "result": result})
        if len(raw) > MAX_RAW:
            raise Blocked("Raw response exceeds the local evidence limit")
        identifier = f"q{len(self.evidence):02}"
        (self.directory/(identifier+".json")).write_bytes(raw)
        self.evidence.append({"id": identifier, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
        self.metrics["raw_response_bytes"] += len(raw)

    async def query(self, tool, **arguments):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise Blocked("Execution deadline exceeded")
        arguments = {"repository": str(self.root), **arguments}
        self.atlas.deadline = self.deadline
        async with asyncio.timeout(remaining):
            value = await self.atlas.call(tool, arguments)
        if not isinstance(value, dict):
            raise Blocked("Unsupported Atlas response")
        self.metrics["atlas_calls"] += 1
        self.record(tool, arguments, value)
        return value

    def git_candidates(self, task):
        words = terms(task)
        if not words:
            return []
        argv = ["grep", "-l", "-i", "-I", "-F"]
        for word in words:
            argv += ["-e", word]
        argv += [self.request.commit, "--", *self.request.allowed_scope]
        raw = self.g(*argv, missing_ok=True)
        self.record("git_grep", {"terms": words}, raw.decode("utf-8"))
        paths = [line.partition(":")[2] for line in raw.decode().splitlines()]
        return sorted({p for p in paths if p in self.tracked},
                      key=lambda p: (Path(p).name == "__init__.py", -sum(word in p.lower() for word in words), p))

    def edge(self, source, target, kind, via):
        if source in self.tracked and target in self.tracked and source != target:
            kind = "imports" if "import" in kind else "calls" if "call" in kind else "dependency"
            self.relationships.append({"source": source, "target": target, "kind": kind, "via": via})

    def read_structure(self, path, result):
        unlinked(self.root/path)
        raw = self.g("show", self.request.commit+":"+path)
        self.record("git_blob", {"path": path, "blob": self.tracked[path]},
                    {"content_sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
        if not path.endswith(".py"):
            from repomind.parsers import ParserRegistry
            from repomind.scanner import classify_file

            classified = classify_file(path, root=self.root)
            if classified is None:
                result["unsupported"].append("symbol_projection:" + Path(path).suffix)
                return
            language, _, _ = classified
            registry = ParserRegistry()
            parser = registry._by_language.get(language)
            if parser is None:
                result["unsupported"].append("symbol_projection:"+Path(path).suffix)
                return
            try:
                parsed = parser.parse(self.root/path, path, raw.decode("utf-8", errors="replace"))
            except (RecursionError, MemoryError, ValueError):
                result["unsupported"].append(f"{language}_parse:{path}")
                return
            if parsed.parse_error:
                result["unsupported"].append(f"{language}_parse:{path}")
                return
            for sym in parsed.symbols[:24]:
                self.symbols.append({"name": sym.name, "file": path, "line": sym.line_start, "via": f"git_{language}"})
            if not parsed.symbols:
                result["unsupported"].append("symbol_projection:"+Path(path).suffix)
            return
        try:
            tree = ast.parse(raw)
        except (SyntaxError, ValueError):
            result["unsupported"].append("python_parse:"+path)
            return
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                self.symbols.append({"name": node.name, "file": path, "line": node.lineno, "via": "git_ast"})
            elif isinstance(node, ast.ImportFrom):
                parent = list(Path(path).parent.parts)
                module = node.module or ""
                prefix = parent[:len(parent)-node.level+1] if node.level else []
                module_path = "/".join([*prefix, *module.split(".")])
                for candidate in (module_path+".py", module_path+"/__init__.py"):
                    self.edge(path, candidate, "imports", "git_ast")

    @staticmethod
    def fit(value, budget):
        value["unsupported"] = list(dict.fromkeys(value["unsupported"]))[:12]
        value["truncated"] = list(dict.fromkeys(value["truncated"]))
        for key in ("relationships", "symbols", "components", "tests", "sources"):
            while len(encode(value)) > max(1024, budget*4) and value[key]:
                if "handoff_budget" not in value["truncated"]:
                    value["truncated"].append("handoff_budget")
                value[key].pop()
        if value["status"] != "BLOCKED" and not value["sources"]:
            value.update(status="BLOCKED", reason="No source fits the context budget")
        if len(encode(value)) > max(1024, budget*4):
            value.clear()
            value.update(schema=SCHEMA, status="BLOCKED", reason="Minimum context exceeds budget",
                         sources=[], tests=[], symbols=[], relationships=[], components=[],
                         truncated=["handoff_budget"], unsupported=[], advisory_only=True)


def eligible_navigation(handoff):
    """Only advisory navigation may enter optional lossy compression."""
    return {"schema": "atlas.worker-navigation.v1",
            "sources": [row["path"] for row in handoff.get("sources", [])],
            "tests": [row["path"] for row in handoff.get("tests", [])],
            "symbols": [{k: row[k] for k in ("name", "file", "line")} for row in handoff.get("symbols", [])],
            "relationships": [{k: row[k] for k in ("source", "target", "kind")} for row in handoff.get("relationships", [])],
            "components": handoff.get("components", []),
            "confidence": handoff.get("confidence", "unavailable"),
            "unsupported": handoff.get("unsupported", []), "truncated": handoff.get("truncated", [])}


def request_from_context(context, task, *, budget=2000, deadline_seconds=60):
    """Bind a standalone request to the existing owner-controlled Loop context."""
    remaining = deadline_seconds
    if context.get("controller_deadline") is not None:
        remaining = min(remaining, context["controller_deadline"] - monotonic())
    if remaining <= 0:
        raise Blocked("Approved controller deadline has expired")
    request = Request(context["worktree_path"], context.get("commit_sha", context.get("base_commit", "")),
                      task, tuple(context.get("provider_disclosure_paths", [])), budget, remaining,
                      tuple(context.get("protected_paths", [])))
    request.validate()
    return request


def shadow_context(context, handoff, eligible_type, *, policy):
    """Return a shadow copy carrying the existing EligibleDiscovery(text) interface."""
    if handoff.get("status") not in {"PASS", "FALLBACK"}:
        raise Blocked("Discovery is unavailable; retain authoritative Git fallback")
    if context.get("controller_deadline") is not None and monotonic() >= context["controller_deadline"]:
        raise Blocked("Approved controller deadline has expired")
    binding = handoff.get("binding", {})
    if binding.get("commit") != context.get("commit_sha", context.get("base_commit")):
        raise Blocked("Shadow revision does not match the approved context")
    if Path(binding.get("repository", "")).resolve() != Path(context["worktree_path"]).resolve():
        raise Blocked("Shadow repository does not match the approved context")
    allowed = context.get("provider_disclosure_paths", [])
    protected = context.get("protected_paths", [])
    paths = [row["path"] for key in ("sources", "tests") for row in handoff[key]]
    paths += [row["file"] for row in handoff["symbols"]]
    paths += [row[key] for row in handoff["relationships"] for key in ("source", "target")]
    if not paths or any(not permits(p, allowed) or permits(p, protected) for p in paths):
        raise Blocked("Shadow discovery exceeds approved disclosure scope")
    if policy.inventory(paths) != paths:
        raise Blocked("Existing owner disclosure policy rejected discovery paths")
    if any(p not in {str(Path(path).parent).replace("\\", "/") for path in paths} for p in handoff["components"]):
        raise Blocked("Shadow component provenance is invalid")
    value = copy.deepcopy(context)
    value["discovery"] = eligible_type(text=encode(eligible_navigation(handoff)).decode())
    return value


async def main_async(args):
    request = Request(**json.loads(Path(args.request).read_text(encoding="utf-8")))
    backend = MCPAtlas(args.atlas, args.atlas_sha256) if args.atlas else None
    worker = DiscoveryWorker(backend)
    if backend:
        async with backend:
            result = await worker.discover(request, route=args.route, evidence_dir=args.evidence_dir)
    else:
        result = await worker.discover(request, route=args.route, evidence_dir=args.evidence_dir)
    print(encode(result).decode())
    return 2 if result["status"] == "BLOCKED" else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, help="Approved request JSON")
    parser.add_argument("--atlas")
    parser.add_argument("--atlas-sha256", default="")
    parser.add_argument("--route", choices=["git", "atlas", "hybrid"], default="hybrid")
    parser.add_argument("--evidence-dir", required=True)
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
