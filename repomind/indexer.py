from __future__ import annotations

import os
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from repomind.architecture import detect_architecture
from repomind.config import Config
from repomind.config_analysis import CONFIG_META_KEY, config_graph_needs_refresh, is_config_path
from repomind.csharp_analysis import csharp_graph_needs_refresh
from repomind.database import (
    INDEX_DIRECTORY,
    INDEX_FILENAME,
    INDEX_SUFFIXES,
    IndexDatabase,
    utc_now,
    validate_index_paths,
)
from repomind.errors import RepoMindError
from repomind.git import inspect_git
from repomind.go_analysis import go_graph_needs_refresh
from repomind.graph import rebuild_dependency_graph
from repomind.java_analysis import java_graph_needs_refresh
from repomind.kotlin_analysis import kotlin_graph_needs_refresh
from repomind.memory import sync_automatic_memory
from repomind.models import ChangeSet, ScannedFile
from repomind.parsers import ParserRegistry
from repomind.parsers.csharp import CSHARP_REVISION, is_csharp_path
from repomind.parsers.go import GO_REVISION, is_go_path
from repomind.parsers.java import JAVA_REVISION, is_java_path
from repomind.parsers.kotlin import KOTLIN_REVISION, is_kotlin_path
from repomind.scanner import RepositoryScanner
from repomind.utils import hash_file

ProgressCallback = Callable[[int, str], None]


@dataclass(slots=True)
class Detection:
    changes: ChangeSet
    scanned: dict[str, ScannedFile]
    hashes: dict[str, str] = field(default_factory=dict)
    metadata_only: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IndexResult:
    changes: ChangeSet
    indexed_files: int
    parsed_files: int
    duration_seconds: float
    index_bytes: int
    parse_errors: int


class Indexer:
    def __init__(self, root: Path, config: Config | None = None) -> None:
        self.root = root.resolve()
        self.config = config or Config.load(self.root)
        self.scanner = RepositoryScanner(self.root, self.config)
        self.parsers = ParserRegistry()

    def initialize(
        self, force: bool = False, progress: ProgressCallback | None = None
    ) -> IndexResult:
        index_path = validate_index_paths(self.root)
        if index_path.exists() and not force:
            raise RepoMindError("Repository is already indexed. Run: repomind refresh")
        if force:
            for suffix in INDEX_SUFFIXES:
                validate_index_paths(self.root)
                candidate = Path(str(index_path) + suffix)
                if candidate.exists():
                    candidate.unlink()
        start = time.perf_counter()
        scanned = list(self.scanner.scan())
        total = len(scanned)
        parse_errors = 0
        with IndexDatabase(self.root, create=True) as database:
            with database.transaction():
                for index, item in enumerate(scanned, start=1):
                    if progress:
                        progress(index, item.path)
                    result = self.parsers.parse(item.absolute_path, item.path, item.language)
                    if result.parse_error:
                        parse_errors += 1
                    database.upsert_file(item, hash_file(item.absolute_path), result)
                rebuild_dependency_graph(database)
                database.replace_architecture(
                    detect_architecture(self.root, (item.path for item in scanned))
                )
                self._record_git(database)
                database.set_meta("last_refresh_at", utc_now())
                database.set_meta("last_refresh_parsed", str(total))
            sync_automatic_memory(database)
            with database.transaction():
                database.set_meta("memory_last_sync_at", utc_now())
        duration = time.perf_counter() - start
        created = tuple(item.path for item in scanned)
        return IndexResult(
            ChangeSet(created=created),
            total,
            total,
            duration,
            _index_size(index_path),
            parse_errors,
        )

    def detect_changes(self, database: IndexDatabase) -> Detection:
        scanned = {item.path: item for item in self.scanner.scan()}
        indexed = database.all_files()
        created = set(scanned) - set(indexed)
        deleted = set(indexed) - set(scanned)
        modified: set[str] = set()
        metadata_only: list[str] = []
        hashes: dict[str, str] = {}
        go_refresh = any(is_go_path(path) for path in indexed) and go_graph_needs_refresh(database)
        kotlin_refresh = any(is_kotlin_path(path) for path in indexed) and kotlin_graph_needs_refresh(database)
        java_refresh = any(is_java_path(path) for path in indexed) and java_graph_needs_refresh(database)
        csharp_refresh = any(is_csharp_path(path) for path in indexed) and csharp_graph_needs_refresh(database)
        has_indexed_configs = any(is_config_path(path) for path in indexed)
        config_refresh = has_indexed_configs and config_graph_needs_refresh(database)
        config_reader_upgrade = has_indexed_configs and database.get_meta(CONFIG_META_KEY) is None
        for path in set(scanned) & set(indexed):
            current = scanned[path]
            previous = indexed[path]
            digest = hash_file(current.absolute_path)
            hashes[path] = digest
            if (
                digest != str(previous["content_hash"])
                or current.language != str(previous["language"])
                or current.purpose != str(previous["purpose"])
                or current.is_test != bool(previous["is_test"])
                or (is_kotlin_path(path) and (kotlin_refresh or not str(previous["summary"]).startswith(KOTLIN_REVISION)))
                or (is_java_path(path) and (java_refresh or not str(previous["summary"]).startswith(JAVA_REVISION)))
                or (is_csharp_path(path) and (csharp_refresh or not str(previous["summary"]).startswith(CSHARP_REVISION)))
                or (
                    is_go_path(path)
                    and (go_refresh or not str(previous["summary"]).startswith(GO_REVISION))
                )
                or (
                    is_config_path(path)
                    and (config_refresh or config_reader_upgrade)
                )
                or (
                    config_reader_upgrade
                    and str(previous["language"])
                    in {"python", "javascript", "typescript", "jsx", "tsx"}
                )
            ):
                modified.add(path)
            elif current.size != int(previous["size"]) or current.mtime_ns != int(
                previous["mtime_ns"]
            ):
                metadata_only.append(path)

        # A delete/create pair with the same content hash is treated as a rename.
        deleted_by_hash: dict[str, list[str]] = {}
        for path in deleted:
            deleted_by_hash.setdefault(str(indexed[path]["content_hash"]), []).append(path)
        renames: list[tuple[str, str]] = []
        for new_path in sorted(created):
            new_digest = hashes.get(new_path)
            if new_digest is None:
                new_digest = hash_file(scanned[new_path].absolute_path)
                hashes[new_path] = new_digest
            old_paths = deleted_by_hash.get(new_digest, [])
            if len(old_paths) == 1:
                old_path = old_paths.pop()
                renames.append((old_path, new_path))
                deleted.remove(old_path)
                created.remove(new_path)

        return Detection(
            ChangeSet(
                created=tuple(sorted(created)),
                modified=tuple(sorted(modified)),
                deleted=tuple(sorted(deleted)),
                renamed=tuple(sorted(renames)),
            ),
            scanned,
            hashes,
            tuple(sorted(metadata_only)),
        )

    def refresh(self, progress: ProgressCallback | None = None) -> IndexResult:
        start = time.perf_counter()
        parse_errors = 0
        with IndexDatabase(self.root) as database:
            detection = self.detect_changes(database)
            changes = detection.changes
            to_parse = [
                *changes.created,
                *changes.modified,
                *(
                    new
                    for old, new in changes.renamed
                    if is_go_path(old) or is_go_path(new) or is_config_path(old) or is_config_path(new) or is_kotlin_path(old) or is_kotlin_path(new)
                ),
            ]
            with database.transaction():
                for old, new in changes.renamed:
                    database.rename_file(old, detection.scanned[new])
                database.delete_files(changes.deleted)
                for index, path in enumerate(to_parse, start=1):
                    if progress:
                        progress(index, path)
                    item = detection.scanned[path]
                    result = self.parsers.parse(item.absolute_path, item.path, item.language)
                    if result.parse_error:
                        parse_errors += 1
                    digest = detection.hashes.get(path) or hash_file(item.absolute_path)
                    database.upsert_file(item, digest, result)
                for path in detection.metadata_only:
                    item = detection.scanned[path]
                    database.connection.execute(
                        "UPDATE files SET size=?, mtime_ns=?, indexed_at=? WHERE path=?",
                        (item.size, item.mtime_ns, utc_now(), path),
                    )
                # Resolution is rebuilt from compact stored imports/references, never by reparsing unchanged files.
                if changes.total:
                    rebuild_dependency_graph(database)
                database.replace_architecture(detect_architecture(self.root, detection.scanned))
                self._record_git(database)
                database.set_meta("last_refresh_at", utc_now())
                database.set_meta("last_refresh_parsed", str(len(to_parse)))
            sync_automatic_memory(database)
            with database.transaction():
                database.set_meta("memory_last_sync_at", utc_now())
            counts = database.counts()
        duration = time.perf_counter() - start
        return IndexResult(
            changes,
            counts["files"],
            len(to_parse),
            duration,
            _index_size(self.root / INDEX_DIRECTORY / INDEX_FILENAME),
            parse_errors,
        )

    @staticmethod
    def _record_git(database: IndexDatabase) -> None:
        git = inspect_git(database.root)
        database.set_git_state(
            {
                "available": git.available,
                "branch": git.branch,
                "head": git.head,
                "changed_files": list(git.changed_files),
                "error": git.error,
            }
        )


def _index_size(path: Path) -> int:
    total = 0
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        with suppress(OSError):
            total += os.path.getsize(candidate)
    return total
