"""Conservative local C# and .NET project topology from existing indexed records."""

from __future__ import annotations

import hashlib
import json
import posixpath
from collections import defaultdict
from itertools import islice
from pathlib import PurePosixPath
from typing import Any

from repomind.database import IndexDatabase
from repomind.parsers.csharp import CSHARP_REVISION, is_dotnet_project_path

CSHARP_META_KEY = "csharp.analysis.v1"
MAX_FILES = 5_000
MAX_RECORDS = 40_000
MAX_EDGES = 20_000
MAX_CANDIDATES = 64
MAX_METADATA = 2_000_000


def fingerprint(database: IndexDatabase) -> str:
    digest = hashlib.sha256()
    for row in database.connection.execute(
        "SELECT source_file_id,target_file_id,kind,source FROM dependencies "
        "WHERE kind LIKE 'csharp-%' ORDER BY source_file_id,target_file_id,kind,source LIMIT ?",
        (MAX_EDGES + 1,),
    ):
        digest.update(json.dumps(tuple(row), separators=(",", ":")).encode())
    return digest.hexdigest()


def load_csharp_analysis(database: IndexDatabase) -> dict[str, Any]:
    raw = database.get_meta(CSHARP_META_KEY)
    if raw is not None and len(raw.encode()) <= MAX_METADATA:
        try:
            value = json.loads(raw)
            if isinstance(value, dict) and isinstance(value.get("files"), dict):
                return value
        except (ValueError, RecursionError):
            pass
    return {
        "files": {},
        "truncated": True,
        "notes": ["C# evidence unavailable; refresh the index."],
    }


def csharp_graph_needs_refresh(database: IndexDatabase) -> bool:
    value = load_csharp_analysis(database)
    return value.get("fingerprint") != fingerprint(database)


def _norm_join(base_dir: str, rel: str) -> str:
    cleaned = rel.strip().replace("\\", "/")
    if base_dir in {"", "."}:
        return posixpath.normpath(cleaned)
    return posixpath.normpath(f"{base_dir}/{cleaned}")


class CSharpTopology:
    def __init__(self, database: IndexDatabase) -> None:
        self.database = database
        rows = list(
            database.connection.execute(
                "SELECT id,path,language,is_test,summary,parse_error FROM files ORDER BY path LIMIT ?",
                (MAX_FILES + 1,),
            )
        )
        self.truncated = len(rows) > MAX_FILES
        self.rows = {int(r["id"]): r for r in rows[:MAX_FILES]}
        self.paths = {str(r["path"]): i for i, r in self.rows.items()}
        self.notes: set[str] = set()
        self.info: dict[str, dict[str, Any]] = {}
        self.refs: dict[int, list[Any]] = defaultdict(list)
        self.imports: dict[int, list[Any]] = defaultdict(list)
        self.symbols: dict[str, list[Any]] = defaultdict(list)
        self.symbol_by_file_qname: dict[tuple[int, str], int] = {}
        self.namespaces: dict[int, list[str]] = defaultdict(list)

        self.projects: dict[str, str] = {}
        for p in self.paths:
            if p.lower().endswith(".csproj"):
                self.projects[str(PurePosixPath(p).parent)] = p
        self.solutions = [p for p in self.paths if p.lower().endswith((".sln", ".slnx"))]

        for query, destination in (
            (
                "SELECT * FROM \"references\" WHERE kind LIKE 'csharp-%' ORDER BY id LIMIT ?",
                self.refs,
            ),
            (
                "SELECT i.* FROM imports i JOIN files f ON f.id=i.file_id WHERE f.language='csharp' ORDER BY i.id LIMIT ?",
                self.imports,
            ),
        ):
            records = list(database.connection.execute(query, (MAX_RECORDS + 1,)))
            if len(records) > MAX_RECORDS:
                self.truncated = True
            for row in records[:MAX_RECORDS]:
                destination[int(row["file_id"])].append(row)

        records = list(
            database.connection.execute(
                "SELECT s.*,f.path,f.is_test,f.language FROM symbols s JOIN files f ON f.id=s.file_id "
                "WHERE f.language='csharp' ORDER BY s.id LIMIT ?",
                (MAX_RECORDS + 1,),
            )
        )
        if len(records) > MAX_RECORDS:
            self.truncated = True
        for row in records[:MAX_RECORDS]:
            self.symbols[str(row["qualified_name"])].append(row)
            self.symbol_by_file_qname[(int(row["file_id"]), str(row["qualified_name"]))] = int(row["id"])

        for identifier, row in self.rows.items():
            path = str(row["path"])
            if row["language"] != "csharp" and not is_dotnet_project_path(path):
                continue
            reasons = [
                str(r["evidence"])
                for r in self.refs[identifier]
                if r["kind"] == "csharp-limitation"
            ]
            supported = bool(
                str(row["summary"]).startswith(CSHARP_REVISION)
                and not row["parse_error"]
                and not self.truncated
            )
            self.info[path] = {
                "supported": supported,
                "module": self.project_dir(path),
                "limitations": reasons[:16],
                "runner_supported": bool(self.projects or self.solutions),
                "coverage": "unknown",
            }
            for ref in self.refs[identifier]:
                if ref["kind"] == "csharp-namespace":
                    self.namespaces[identifier].append(str(ref["target"]))

    def project_dir(self, path: str) -> str:
        owners = [p for p in self.projects if p == "." or path.startswith(p + "/")]
        if owners:
            return max(owners, key=lambda p: len(PurePosixPath(p).parts) if p != "." else 0)
        return "."

    def edges(self) -> list[tuple[int, int, int | None, int | None, str, float, str]]:
        edges: set[tuple[int, int, int | None, int | None, str, float, str]] = set()
        if self.truncated:
            self.notes.add("C# topology budget exceeded; no C# graph promoted")
            return []

        visible: dict[str, set[str]] = {owner: {owner} for owner in self.projects}

        # 1. Solution (.sln/.slnx) -> .csproj
        for sln_path in self.solutions:
            sln_id = self.paths[sln_path]
            sln_dir = str(PurePosixPath(sln_path).parent)
            for ref in self.refs[sln_id]:
                if ref["kind"] == "csharp-sln-project":
                    target_proj = _norm_join(sln_dir, str(ref["target"]))
                    if target_proj in self.paths:
                        edges.add((sln_id, self.paths[target_proj], None, None, "csharp-sln-project", 0.9, str(ref["evidence"])))

        # 2. .csproj ProjectReference -> .csproj (with cycle detection)
        direct_proj_deps: dict[str, set[str]] = defaultdict(set)
        for owner, proj_path in self.projects.items():
            proj_id = self.paths[proj_path]
            for ref in self.refs[proj_id]:
                if ref["kind"] == "csharp-project-ref":
                    target_proj = _norm_join(owner, str(ref["target"]))
                    if target_proj in self.paths:
                        target_dir = str(PurePosixPath(target_proj).parent)
                        if target_dir != owner:
                            direct_proj_deps[owner].add(target_dir)
                            visible[owner].add(target_dir)
                        edges.add((proj_id, self.paths[target_proj], None, None, "csharp-project-ref", 0.9, str(ref["evidence"])))

        # Detect cycles safely without infinite traversal
        visiting: set[str] = set()
        visited: set[str] = set()

        def _check_cycle(node: str) -> None:
            if node in visited:
                return
            if node in visiting:
                self.notes.add(f"ProjectReference cycle detected involving {node}")
                return
            visiting.add(node)
            for nxt in direct_proj_deps.get(node, ()):
                _check_cycle(nxt)
            visiting.remove(node)
            visited.add(node)

        for owner in self.projects:
            _check_cycle(owner)

        # 3. Collect project-wide global usings
        global_usings: dict[str, list[str]] = defaultdict(list)
        for fid, row in self.rows.items():
            if row["language"] != "csharp" or row["parse_error"]:
                continue
            owner = self.project_dir(str(row["path"]))
            for ref in self.refs[fid]:
                if ref["kind"] == "csharp-global-using":
                    global_usings[owner].append(str(ref["target"]))

        # 4. Index symbols by (namespace, qname)
        ns_symbols: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for qname, sym_rows in self.symbols.items():
            for sym in sym_rows:
                fid = int(sym["file_id"])
                for ns in self.namespaces.get(fid, [""]):
                    ns_symbols[(ns, qname)].append(sym)

        # 5. Resolve C# usings, aliases, static usings, and same-namespace references
        for source_id, row in self.rows.items():
            if row["language"] != "csharp" or row["parse_error"]:
                continue
            path = str(row["path"])
            owner = self.project_dir(path)
            is_test = bool(row["is_test"])
            allowed_projects = set(visible.get(owner, {owner}))

            def _visible_candidates(
                cands: list[Any],
                _source_id: int = source_id,
                _is_test: bool = is_test,
                _allowed: set[str] = allowed_projects,
            ) -> list[Any]:
                out = []
                for c in cands[:MAX_CANDIDATES]:
                    cfid = int(c["file_id"])
                    if cfid == _source_id:
                        continue
                    if not _is_test and bool(c["is_test"]):
                        continue
                    cmod = self.project_dir(str(c["path"]))
                    if cmod in _allowed or cmod == ".":
                        out.append(c)
                return out

            using_namespaces: list[str] = list(global_usings.get(owner, []))
            aliased_targets: dict[str, list[Any]] = defaultdict(list)
            static_targets: dict[str, list[Any]] = defaultdict(list)

            for imp in self.imports.get(source_id, []):
                mod = str(imp["module"])
                alias = imp["alias"]
                if alias == "static" and "." in mod:
                    ns_part, type_part = mod.rsplit(".", 1)
                    cands = _visible_candidates(ns_symbols.get((ns_part, type_part), []))
                    if len({int(c["file_id"]) for c in cands}) == 1:
                        c = cands[0]
                        edges.add((source_id, int(c["file_id"]), None, int(c["id"]), "csharp-import", 0.9, f"using static {mod}"))
                        static_targets[type_part].append(c)
                elif alias and alias != "static" and "." in mod:
                    ns_part, type_part = mod.rsplit(".", 1)
                    cands = _visible_candidates(ns_symbols.get((ns_part, type_part), []))
                    if len({int(c["file_id"]) for c in cands}) == 1:
                        c = cands[0]
                        edges.add((source_id, int(c["file_id"]), None, int(c["id"]), "csharp-import", 0.9, f"using {alias} = {mod}"))
                        aliased_targets[str(alias)].append(c)
                else:
                    if mod not in using_namespaces:
                        using_namespaces.append(mod)

            file_namespaces = self.namespaces.get(source_id, [""])
            search_namespaces = list(dict.fromkeys([*file_namespaces, *using_namespaces]))

            for ref in self.refs.get(source_id, []):
                if ref["kind"] != "csharp-reference":
                    continue
                target_name = str(ref["target"])
                caller_qname = str(ref["source_symbol"] or "")
                src_sym_id = self.symbol_by_file_qname.get((source_id, caller_qname))

                cands = aliased_targets.get(target_name, []) or static_targets.get(target_name, [])
                if not cands:
                    matched: list[Any] = []
                    for ns in search_namespaces:
                        matched.extend(ns_symbols.get((ns, target_name), []))
                    cands = _visible_candidates(matched)

                unique_files = {int(c["file_id"]) for c in cands}
                if len(unique_files) == 1:
                    c = cands[0]
                    tgt_sym_id = int(c["id"]) if len(cands) == 1 else None
                    edges.add((source_id, int(c["file_id"]), src_sym_id, tgt_sym_id, "csharp-reference", 0.75, f"ref {target_name}"))
                elif len(unique_files) > 1:
                    # Allow partial declarations in the same project/namespace when all share same qualified_name
                    same_proj_files = {int(c["file_id"]) for c in cands if self.project_dir(str(c["path"])) == owner}
                    if len(same_proj_files) == 1:
                        c = next(c for c in cands if int(c["file_id"]) in same_proj_files)
                        edges.add((source_id, int(c["file_id"]), src_sym_id, int(c["id"]), "csharp-reference", 0.75, f"ref {target_name}"))

        if len(edges) > MAX_EDGES:
            self.notes.add("C# dependency edge limit reached; truncated")
        return sorted(
            islice(edges, MAX_EDGES),
            key=lambda e: (e[0], e[1], e[2] if e[2] is not None else -1, e[3] if e[3] is not None else -1, e[4], e[5], e[6]),
        )

    def save(self, edge_count: int) -> None:
        if self.truncated:
            for info in self.info.values():
                info["supported"] = False
        payload = {
            "version": 1,
            "schema": CSHARP_META_KEY,
            "scope": "Bounded static C#/.NET declarations and local references; no Roslyn/MSBuild/runtime coverage.",
            "truncated": self.truncated,
            "notes": sorted(self.notes)[:32],
            "edge_count": edge_count,
            "fingerprint": fingerprint(self.database),
            "limits": {
                "files": MAX_FILES,
                "records": MAX_RECORDS,
                "edges": MAX_EDGES,
                "source_bytes": 256000,
            },
            "files": self.info,
        }
        encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        if len(encoded.encode()) > MAX_METADATA:
            encoded = json.dumps(
                {
                    "version": 1,
                    "files": {},
                    "truncated": True,
                    "notes": ["C# metadata exceeded size budget."],
                    "fingerprint": fingerprint(self.database),
                },
                separators=(",", ":"),
                sort_keys=True,
            )
        self.database.set_meta(CSHARP_META_KEY, encoded)
