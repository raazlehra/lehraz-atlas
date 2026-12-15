"""Conservative local Kotlin/Gradle topology from existing indexed records."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from itertools import islice
from pathlib import PurePosixPath
from typing import Any

from repomind.database import IndexDatabase
from repomind.parsers.kotlin import GRADLE_NAMES, KOTLIN_REVISION

KOTLIN_META_KEY = "kotlin.analysis.v1"
MAX_FILES = 5_000
MAX_RECORDS = 40_000
MAX_EDGES = 20_000
MAX_CANDIDATES = 64
MAX_METADATA = 2_000_000


def fingerprint(database: IndexDatabase) -> str:
    digest = hashlib.sha256()
    for row in database.connection.execute(
        "SELECT source_file_id,target_file_id,kind,source FROM dependencies WHERE kind LIKE 'kotlin-%' ORDER BY source_file_id,target_file_id,kind,source LIMIT ?",
        (MAX_EDGES + 1,),
    ):
        digest.update(json.dumps(tuple(row), separators=(",", ":")).encode())
    return digest.hexdigest()


def load_kotlin_analysis(database: IndexDatabase) -> dict[str, Any]:
    raw = database.get_meta(KOTLIN_META_KEY)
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
        "notes": ["Kotlin evidence unavailable; refresh the index."],
    }


def kotlin_graph_needs_refresh(database: IndexDatabase) -> bool:
    value = load_kotlin_analysis(database)
    return value.get("fingerprint") != fingerprint(database)


class KotlinTopology:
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
        self.packages: dict[int, str] = {}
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
                "SELECT * FROM \"references\" WHERE kind LIKE 'kotlin-%' ORDER BY id LIMIT ?",
                self.refs,
            ),
            (
                "SELECT i.* FROM imports i JOIN files f ON f.id=i.file_id WHERE f.language='kotlin' ORDER BY i.id LIMIT ?",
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
                "SELECT s.*,f.path,f.is_test FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.language='kotlin' ORDER BY s.id LIMIT ?",
                (MAX_RECORDS + 1,),
            )
        )
        if len(records) > MAX_RECORDS:
            self.truncated = True
        for row in records[:MAX_RECORDS]:
            self.symbols[str(row["qualified_name"])].append(row)
        for identifier, row in self.rows.items():
            path = str(row["path"])
            if row["language"] != "kotlin" and PurePosixPath(path).name not in GRADLE_NAMES:
                continue
            reasons = [
                str(r["evidence"])
                for r in self.refs[identifier]
                if r["kind"] == "kotlin-limitation"
            ]
            supported = bool(
                str(row["summary"]).startswith(KOTLIN_REVISION)
                and not row["parse_error"]
                and not path.endswith(".kts")
                and not self.truncated
            )
            self.info[path] = {
                "supported": supported,
                "module": self.module(path),
                "limitations": reasons[:16],
                "runner_supported": False,
                "coverage": "unknown",
            }
            for ref in self.refs[identifier]:
                if ref["kind"] == "kotlin-package":
                    self.packages[identifier] = str(ref["target"])

    def module(self, path: str) -> str:
        owners = [p for p in self.builds if p == "." or path.startswith(p + "/")]
        if owners:
            return max(owners, key=lambda p: len(PurePosixPath(p).parts) if p != "." else 0)
        parts = PurePosixPath(path).parts
        return "/".join(parts[: parts.index("src")]) or "." if "src" in parts else "."

    def edges(self) -> list[tuple[int, int, str, float, str]]:
        edges: set[tuple[int, int, str, float, str]] = set()
        if self.truncated:
            self.notes.add("Kotlin topology budget exceeded; no Kotlin graph promoted")
            return []
        project_map: dict[str, str] = {}
        blocked_roots: set[str] = set()
        for setting in self.settings:
            owner = str(PurePosixPath(setting).parent)
            refs = self.refs[self.paths[setting]]
            if any(r["kind"] == "kotlin-limitation" for r in refs):
                blocked_roots.add(owner)
                self.notes.add("Dynamic/custom Gradle settings mapping unresolved: " + setting)
                continue
            for ref in refs:
                if ref["kind"] == "kotlin-include":
                    root = "/".join(
                        filter(
                            None,
                            (
                                "" if owner == "." else owner,
                                str(ref["target"]).lstrip(":").replace(":", "/"),
                            ),
                        )
                    )
                    if root in self.builds:
                        key = owner + ":" + str(ref["target"])
                        project_map[key] = root
                        edges.add(
                            (
                                self.paths[setting],
                                self.paths[self.builds[root]],
                                "kotlin-gradle-module",
                                0.9,
                                str(ref["evidence"]),
                            )
                        )
        visible: dict[str, set[str]] = {owner: {owner} for owner in self.builds}
        unit: dict[str, set[str]] = defaultdict(set)
        instrumentation: dict[str, set[str]] = defaultdict(set)
        for owner, build in self.builds.items():
            settings = [
                p
                for p in self.settings
                if str(PurePosixPath(p).parent) == "."
                or owner.startswith(str(PurePosixPath(p).parent) + "/")
            ]
            if not settings:
                continue
            setting = max(settings, key=len)
            settings_root = str(PurePosixPath(setting).parent)
            if settings_root in blocked_roots:
                continue
            for ref in self.refs[self.paths[build]]:
                if ref["kind"] in {
                    "kotlin-project",
                    "kotlin-unit-project",
                    "kotlin-instrumentation-project",
                }:
                    target = project_map.get(settings_root + ":" + str(ref["target"]))
                    if target and target != owner:
                        if ref["kind"] == "kotlin-project":
                            visible[owner].add(target)
                        elif ref["kind"] == "kotlin-unit-project":
                            unit[owner].add(target)
                        else:
                            instrumentation[owner].add(target)
                        edges.add(
                            (
                                self.paths[build],
                                self.paths[self.builds[target]],
                                "kotlin-gradle-project",
                                0.85,
                                str(ref["evidence"]),
                            )
                        )
        # Explicit imports require a single visible, non-test declaration. No global-name guessing.
        for source_id, package in self.packages.items():
            source = self.rows.get(source_id)
            if source is None or source["parse_error"]:
                continue
            path = str(source["path"])
            owner = self.module(path)
            scope = set(visible.get(owner, {owner}))
            if "/src/test/" in "/" + path:
                scope.update(unit[owner])
            if "/src/androidTest/" in "/" + path:
                scope.update(instrumentation[owner])
            notes = self.info[path]["limitations"]
            imported: dict[str, list[str]] = defaultdict(list)
            stars: list[str] = []

            def resolve(name: str, scope: set[str] = scope, notes: list[str] = notes) -> Any:
                candidates = list(
                    islice(
                        (
                            r
                            for r in self.symbols.get(name, [])
                            if not r["is_test"]
                            and self.module(str(r["path"])) in scope
                            and not self.rows[int(r["file_id"])]["parse_error"]
                            and bool(r["exported"])
                        ),
                        MAX_CANDIDATES + 1,
                    )
                )
                if len(candidates) > MAX_CANDIDATES:
                    self.truncated = True
                    self.notes.add("Kotlin resolution candidate budget exceeded")
                    return None
                files = {int(r["file_id"]): r for r in candidates}
                if len(files) == 1:
                    return next(iter(files.values()))
                if len(candidates) > 1 and len(notes) < 16:
                    notes.append("Ambiguous local declaration: " + name)
                return None

            def add(
                target: Any,
                kind: str,
                evidence: str,
                confidence: float = 0.85,
                source_id: int = source_id,
                source: Any = source,
            ) -> None:
                target_id = int(target["file_id"])
                if target_id == source_id:
                    return
                edges.add((source_id, target_id, kind, confidence, evidence))
                if source["is_test"] and not target["is_test"]:
                    edges.add((source_id, target_id, "test-target", 0.85, evidence))

            for imp in self.imports[source_id]:
                name = str(imp["module"])
                if name.endswith(".*"):
                    stars.append(name[:-2])
                    continue
                key = str(imp["alias"] or imp["imported_name"])
                imported[key].append(name)
            for imp in self.imports[source_id]:
                name = str(imp["module"])
                if name.endswith(".*"):
                    continue
                key = str(imp["alias"] or imp["imported_name"])
                target = resolve(name)
                if target is not None and len(imported[key]) == 1:
                    add(target, "kotlin-import", f"line {imp['line']}: explicit import {name}")
                    self.database.connection.execute(
                        "UPDATE imports SET resolved_file_id=? WHERE id=?",
                        (int(target["file_id"]), int(imp["id"])),
                    )
                elif len(notes) < 16:
                    notes.append("Unresolved/external or mixed-source import: " + name)
            namespace = (
                [
                    str(r["target"])
                    for r in self.refs[self.paths[self.builds[owner]]]
                    if r["kind"] == "kotlin-namespace"
                ]
                if owner in self.builds
                else []
            )
            for ref in self.refs[source_id]:
                kind = str(ref["kind"])
                name = str(ref["target"])
                if kind == "kotlin-use":
                    head, _, tail = name.partition(".")
                    names = imported.get(head, [])
                    if names:
                        targets = [resolve(n + ("." + tail if tail else "")) for n in names]
                        targets = [r for r in targets if r is not None]
                    elif "." in name:
                        targets = [resolve(name)]
                    else:
                        targets = [
                            resolve(".".join(filter(None, (p, name)))) for p in [package, *stars]
                        ]
                    candidates = {int(r["id"]): r for r in targets if r is not None}
                    if len(candidates) == 1:
                        add(
                            next(iter(candidates.values())),
                            "kotlin-reference",
                            str(ref["evidence"]),
                        )
                    elif len(candidates) > 1 and len(notes) < 16:
                        notes.append("Ambiguous Kotlin reference: " + name)
                elif (
                    kind == "kotlin-resource"
                    and not any(
                        r["kind"] == "kotlin-limitation"
                        and r["target"] in {"resource-shadow", "declaration"}
                        for r in self.refs[source_id]
                    )
                    and len(namespace) == 1
                    and (
                        package == namespace[0]
                        and "R" not in imported
                        or imported.get("R") == [namespace[0] + ".R"]
                    )
                ):
                    # Only own-module literal XML file resources. Values/id/generated/variant resources stay unknown.
                    category, _, resource = name.partition("/")
                    if category not in {
                        "layout",
                        "drawable",
                        "menu",
                        "xml",
                        "navigation",
                        "anim",
                        "color",
                    }:
                        continue
                    prefix = "" if owner == "." else owner + "/"
                    target_id = self.paths.get(
                        prefix + "src/main/res/" + category + "/" + resource + ".xml"
                    )
                    if target_id is not None and "R" not in {
                        str(r["name"]) for r in self.symbols.get(package + ".R", [])
                    }:
                        edges.add(
                            (source_id, target_id, "kotlin-resource", 0.85, str(ref["evidence"]))
                        )
            if len(edges) > MAX_EDGES:
                self.truncated = True
                self.notes.add("Kotlin edge budget exceeded; graph not promoted")
                return []
        if self.truncated or len(edges) > MAX_EDGES:
            self.truncated = True
            self.notes.add("Kotlin edge budget exceeded; graph not promoted")
            return []
        return sorted(edges)

    def save(self, edge_count: int) -> None:
        if self.truncated:
            for info in self.info.values():
                info["supported"] = False
        value = {
            "version": 1,
            "files": self.info,
            "truncated": self.truncated,
            "notes": sorted(self.notes),
            "edge_count": edge_count,
            "fingerprint": fingerprint(self.database),
            "limits": {
                "files": MAX_FILES,
                "records": MAX_RECORDS,
                "edges": MAX_EDGES,
                "source_bytes": 256000,
            },
            "scope": "Static local Kotlin/Gradle evidence only; compiler, variant, Java interop, runtime calls and coverage remain unknown.",
        }
        raw = json.dumps(value, separators=(",", ":"), sort_keys=True)
        if len(raw.encode()) > MAX_METADATA:
            raw = json.dumps(
                {
                    "version": 1,
                    "files": {},
                    "truncated": True,
                    "notes": ["Kotlin metadata budget exceeded"],
                    "fingerprint": fingerprint(self.database),
                }
            )
        self.database.set_meta(KOTLIN_META_KEY, raw)
