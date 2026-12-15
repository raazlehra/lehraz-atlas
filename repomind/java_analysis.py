"""Conservative local Java/Maven/Gradle topology from existing indexed records."""

from __future__ import annotations

import hashlib
import json
import posixpath
from collections import defaultdict
from itertools import islice
from pathlib import PurePosixPath
from typing import Any

from repomind.database import IndexDatabase
from repomind.parsers.java import JAVA_REVISION, POM_NAMES

JAVA_META_KEY = "java.analysis.v1"
MAX_FILES = 5_000
MAX_RECORDS = 40_000
MAX_EDGES = 20_000
MAX_CANDIDATES = 64
MAX_METADATA = 2_000_000


def fingerprint(database: IndexDatabase) -> str:
    digest = hashlib.sha256()
    for row in database.connection.execute(
        "SELECT source_file_id,target_file_id,kind,source FROM dependencies "
        "WHERE kind LIKE 'java-%' ORDER BY source_file_id,target_file_id,kind,source LIMIT ?",
        (MAX_EDGES + 1,),
    ):
        digest.update(json.dumps(tuple(row), separators=(",", ":")).encode())
    return digest.hexdigest()


def load_java_analysis(database: IndexDatabase) -> dict[str, Any]:
    raw = database.get_meta(JAVA_META_KEY)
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
        "notes": ["Java evidence unavailable; refresh the index."],
    }


def java_graph_needs_refresh(database: IndexDatabase) -> bool:
    value = load_java_analysis(database)
    return value.get("fingerprint") != fingerprint(database)


def _norm_join(base_dir: str, rel: str) -> str:
    cleaned = rel.strip().replace("\\", "/")
    if base_dir in {"", "."}:
        return posixpath.normpath(cleaned)
    return posixpath.normpath(f"{base_dir}/{cleaned}")


class JavaTopology:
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
        self.kotlin_refs: dict[int, list[Any]] = defaultdict(list)
        self.imports: dict[int, list[Any]] = defaultdict(list)
        self.symbols: dict[str, list[Any]] = defaultdict(list)
        self.symbol_by_file_qname: dict[tuple[int, str], int] = {}
        self.packages: dict[int, str] = {}
        self.poms = {
            str(PurePosixPath(p).parent): p
            for p in self.paths
            if PurePosixPath(p).name in POM_NAMES
        }
        self.builds = {
            str(PurePosixPath(p).parent): p
            for p in self.paths
            if PurePosixPath(p).name in {"build.gradle", "build.gradle.kts"}
        }
        self.settings = [
            p for p in self.paths if PurePosixPath(p).name.startswith("settings.gradle")
        ]

        for query, destination in (
            (
                "SELECT * FROM \"references\" WHERE kind LIKE 'java-%' ORDER BY id LIMIT ?",
                self.refs,
            ),
            (
                "SELECT * FROM \"references\" WHERE kind LIKE 'kotlin-%' ORDER BY id LIMIT ?",
                self.kotlin_refs,
            ),
            (
                "SELECT i.* FROM imports i JOIN files f ON f.id=i.file_id WHERE f.language='java' ORDER BY i.id LIMIT ?",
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
                "WHERE f.language IN ('java', 'kotlin') ORDER BY s.id LIMIT ?",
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
            if row["language"] == "kotlin":
                for ref in self.kotlin_refs[identifier]:
                    if ref["kind"] == "kotlin-package":
                        self.packages[identifier] = str(ref["target"])
                continue
            if row["language"] != "java" and PurePosixPath(path).name not in POM_NAMES:
                continue
            supported = bool(
                str(row["summary"]).startswith(JAVA_REVISION)
                and not row["parse_error"]
                and not self.truncated
            )
            self.info[path] = {
                "supported": supported,
                "module": self.module(path),
                "limitations": [],
                "runner_supported": bool(self.poms or self.builds),
                "coverage": "unknown",
            }
            for ref in self.refs[identifier]:
                if ref["kind"] == "java-package":
                    self.packages[identifier] = str(ref["target"])

    def module(self, path: str) -> str:
        roots = set(self.poms) | set(self.builds)
        owners = [p for p in roots if p == "." or path.startswith(p + "/")]
        if owners:
            return max(owners, key=lambda p: len(PurePosixPath(p).parts) if p != "." else 0)
        parts = PurePosixPath(path).parts
        return "/".join(parts[: parts.index("src")]) or "." if "src" in parts else "."

    def edges(self) -> list[tuple[int, int, int | None, int | None, str, float, str]]:
        edges: set[tuple[int, int, int | None, int | None, str, float, str]] = set()
        if self.truncated:
            self.notes.add("Java topology budget exceeded; no Java graph promoted")
            return []

        all_modules = set(self.poms) | set(self.builds)
        visible: dict[str, set[str]] = {owner: {owner} for owner in all_modules}
        test_visible: dict[str, set[str]] = defaultdict(set)

        # 1. Maven pom.xml module & dependency resolution
        coord_to_module: dict[str, str] = {}
        for owner, pom_path in self.poms.items():
            for ref in self.refs[self.paths[pom_path]]:
                if ref["kind"] == "java-maven-coord":
                    coord_to_module[str(ref["target"])] = owner

        for owner, pom_path in self.poms.items():
            pom_id = self.paths[pom_path]
            for ref in self.refs[pom_id]:
                kind = str(ref["kind"])
                target_text = str(ref["target"])
                if kind == "java-maven-module":
                    mod_dir = _norm_join(owner, target_text)
                    if mod_dir in self.poms:
                        edges.add((pom_id, self.paths[self.poms[mod_dir]], None, None, "java-maven-module", 0.9, str(ref["evidence"])))
                elif kind == "java-maven-parent":
                    parent_pom = _norm_join(owner, target_text)
                    if PurePosixPath(parent_pom).name in POM_NAMES and parent_pom in self.paths:
                        edges.add((pom_id, self.paths[parent_pom], None, None, "java-maven-parent", 0.9, str(ref["evidence"])))
                elif kind == "java-maven-dep":
                    dep_owner = coord_to_module.get(target_text)
                    if dep_owner and dep_owner != owner:
                        scope = str(ref["source_symbol"] or "")
                        if scope == "test":
                            test_visible[owner].add(dep_owner)
                        else:
                            visible[owner].add(dep_owner)
                        edges.add((pom_id, self.paths[self.poms[dep_owner]], None, None, "java-maven-project", 0.85, str(ref["evidence"])))

        # 2. Reuse Gradle settings/build module & project references
        project_map: dict[str, str] = {}
        for setting in self.settings:
            owner = str(PurePosixPath(setting).parent)
            refs = self.kotlin_refs[self.paths[setting]]
            if any(r["kind"] == "kotlin-limitation" for r in refs):
                continue
            for ref in refs:
                if ref["kind"] == "kotlin-include":
                    root = "/".join(
                        filter(None, ("" if owner == "." else owner, str(ref["target"]).lstrip(":").replace(":", "/")))
                    )
                    if root in self.builds:
                        project_map[owner + ":" + str(ref["target"])] = root
                        edges.add((self.paths[setting], self.paths[self.builds[root]], None, None, "java-gradle-module", 0.9, str(ref["evidence"])))

        for owner, build in self.builds.items():
            settings = [
                p for p in self.settings
                if str(PurePosixPath(p).parent) == "." or owner.startswith(str(PurePosixPath(p).parent) + "/")
            ]
            if not settings:
                continue
            setting = max(settings, key=len)
            settings_root = str(PurePosixPath(setting).parent)
            for ref in self.kotlin_refs[self.paths[build]]:
                if ref["kind"] in {"kotlin-project", "kotlin-unit-project", "kotlin-instrumentation-project"}:
                    target = project_map.get(settings_root + ":" + str(ref["target"]))
                    if target and target != owner:
                        if ref["kind"] == "kotlin-project":
                            visible[owner].add(target)
                        else:
                            test_visible[owner].add(target)
                        edges.add((self.paths[build], self.paths[self.builds[target]], None, None, "java-gradle-project", 0.85, str(ref["evidence"])))

        # 3. Java module-info.java requires
        java_module_files: dict[str, int] = {}
        for sym_list in self.symbols.values():
            for sym in sym_list:
                if sym["language"] == "java" and sym["kind"] == "module":
                    java_module_files[str(sym["name"])] = int(sym["file_id"])
        for file_id, refs in self.refs.items():
            for ref in refs:
                if ref["kind"] == "java-module-requires":
                    target_fid = java_module_files.get(str(ref["target"]))
                    if target_fid and target_fid != file_id:
                        edges.add((file_id, target_fid, None, None, "java-module-requires", 0.9, str(ref["evidence"])))

        # 4. Java imports, static imports, same-package references, and proven Java->Kotlin interop
        pkg_symbols: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for qname, sym_rows in self.symbols.items():
            for sym in sym_rows:
                fid = int(sym["file_id"])
                pkg = self.packages.get(fid, "")
                if pkg:
                    short_qname = qname[len(pkg) + 1 :] if qname.startswith(pkg + ".") else qname
                    pkg_symbols[(pkg, short_qname)].append(sym)

        for source_id, row in self.rows.items():
            if row["language"] != "java" or row["parse_error"]:
                continue
            path = str(row["path"])
            owner = self.module(path)
            is_test = bool(row["is_test"])
            allowed_modules = set(visible.get(owner, {owner}))
            if is_test:
                allowed_modules |= test_visible.get(owner, set())

            def _visible_candidates(
                cands: list[Any],
                _source_id: int = source_id,
                _is_test: bool = is_test,
                _allowed: set[str] = allowed_modules,
            ) -> list[Any]:
                out = []
                for c in cands[:MAX_CANDIDATES]:
                    cfid = int(c["file_id"])
                    if cfid == _source_id:
                        continue
                    if not _is_test and bool(c["is_test"]):
                        continue
                    cmod = self.module(str(c["path"]))
                    if cmod in _allowed or cmod == ".":
                        out.append(c)
                return out

            imported_names: dict[str, list[Any]] = defaultdict(list)
            wildcard_pkgs: list[str] = []

            for imp in self.imports.get(source_id, []):
                mod = str(imp["module"])
                is_static = imp["alias"] == "static"
                if mod.endswith(".*"):
                    pkg_prefix = mod[:-2]
                    if is_static and "." in pkg_prefix:
                        # import static pkg.Class.* -> look up pkg + Class.*
                        cls_pkg, cls_name = pkg_prefix.rsplit(".", 1)
                        cands = _visible_candidates(
                            [s for s in pkg_symbols.get((cls_pkg, cls_name), [])]
                        )
                        if len({int(c["file_id"]) for c in cands}) == 1:
                            c = cands[0]
                            kind = "java-kotlin-interop" if c["language"] == "kotlin" else "java-import"
                            edges.add((source_id, int(c["file_id"]), None, int(c["id"]), kind, 0.85, f"import static {mod}"))
                    else:
                        wildcard_pkgs.append(pkg_prefix)
                    continue

                if "." not in mod:
                    continue
                if is_static:
                    # import static pkg.Class.member -> try pkg + Class.member, then pkg + Class
                    parts = mod.rsplit(".", 2)
                    if len(parts) == 3:
                        pkg_part, cls_part, mem_part = parts
                        cands = _visible_candidates(pkg_symbols.get((pkg_part, f"{cls_part}.{mem_part}"), []))
                        if not cands:
                            cands = _visible_candidates(pkg_symbols.get((pkg_part, cls_part), []))
                        if len({int(c["file_id"]) for c in cands}) == 1:
                            c = cands[0]
                            kind = "java-kotlin-interop" if c["language"] == "kotlin" else "java-import"
                            edges.add((source_id, int(c["file_id"]), None, int(c["id"]), kind, 0.9, f"import static {mod}"))
                            imported_names[mem_part].append(c)
                else:
                    pkg_part, cls_part = mod.rsplit(".", 1)
                    cands = _visible_candidates(pkg_symbols.get((pkg_part, cls_part), []))
                    if len({int(c["file_id"]) for c in cands}) == 1:
                        c = cands[0]
                        kind = "java-kotlin-interop" if c["language"] == "kotlin" else "java-import"
                        edges.add((source_id, int(c["file_id"]), None, int(c["id"]), kind, 0.95, f"import {mod}"))
                        imported_names[cls_part].append(c)
                    elif len({int(c["file_id"]) for c in cands}) > 1:
                        self.info[path]["limitations"].append(f"Ambiguous import: {mod}")

            # Lexical references: check imported names, same-package, or unique wildcard package
            pkg = self.packages.get(source_id, "")
            for ref in self.refs.get(source_id, []):
                if ref["kind"] != "java-reference":
                    continue
                target_name = str(ref["target"])
                caller_qname = str(ref["source_symbol"] or "")
                src_sym_id = self.symbol_by_file_qname.get((source_id, caller_qname))

                cands = imported_names.get(target_name, [])
                if not cands and pkg:
                    cands = _visible_candidates(pkg_symbols.get((pkg, target_name), []))
                if not cands and len(wildcard_pkgs) == 1:
                    cands = _visible_candidates(pkg_symbols.get((wildcard_pkgs[0], target_name), []))

                unique_files = {int(c["file_id"]) for c in cands}
                if len(unique_files) == 1:
                    c = cands[0]
                    target_sym_id = int(c["id"]) if len(cands) == 1 else None
                    kind = "java-kotlin-interop" if c["language"] == "kotlin" else "java-reference"
                    edges.add((source_id, int(c["file_id"]), src_sym_id, target_sym_id, kind, 0.75, f"ref {target_name}"))

        if len(edges) > MAX_EDGES:
            self.notes.add("Java dependency edge limit reached; truncated")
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
            "schema": JAVA_META_KEY,
            "scope": "Bounded static Java/Maven/Gradle declarations and local references; no compiler/runtime coverage.",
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
                    "notes": ["Java metadata exceeded size budget."],
                    "fingerprint": fingerprint(self.database),
                },
                separators=(",", ":"),
                sort_keys=True,
            )
        self.database.set_meta(JAVA_META_KEY, encoded)
