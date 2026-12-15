from __future__ import annotations

from pathlib import Path

from repomind.models import ParseResult
from repomind.parsers.base import StructuralParser
from repomind.parsers.config import CONFIG_INTELLIGENCE_EXTENSIONS, ConfigParser
from repomind.parsers.csharp import CSharpParser, is_dotnet_project_path
from repomind.parsers.fallback import FallbackParser, PlainTextParser
from repomind.parsers.go import GoManifestParser, GoParser
from repomind.parsers.java import POM_NAMES, JavaParser
from repomind.parsers.javascript import JavaScriptParser
from repomind.parsers.kotlin import GRADLE_NAMES, KotlinParser
from repomind.parsers.python import PythonParser
from repomind.parsers.treesitter import TreeSitterJavaScriptParser


class ParserRegistry:
    def __init__(self) -> None:
        parsers: list[StructuralParser] = [
            PythonParser(),
            JavaScriptParser(),
            FallbackParser(),
            GoParser(),
            KotlinParser(),
            JavaParser(),
            CSharpParser(),
            PlainTextParser(),
        ]
        self._by_language: dict[str, StructuralParser] = {}
        self.backend_by_language: dict[str, str] = {}
        for parser in parsers:
            for language in parser.languages:
                self._by_language[language] = parser
                self.backend_by_language[language] = type(parser).__name__
        for language in ("javascript", "jsx", "typescript", "tsx"):
            try:
                parser = TreeSitterJavaScriptParser(language)
            except (ImportError, AttributeError, TypeError, ValueError):
                continue
            self._by_language[language] = parser
            self.backend_by_language[language] = type(parser).__name__
        self._plain = PlainTextParser()
        self._go_manifest = GoManifestParser()
        self._config = ConfigParser()
        self._kotlin = KotlinParser()
        self._java = JavaParser()
        self._csharp = CSharpParser()

    @property
    def supported_languages(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_language))

    @property
    def tree_sitter_languages(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                language
                for language, backend in self.backend_by_language.items()
                if backend == "TreeSitterJavaScriptParser"
            )
        )

    def parse(self, path: Path, relative_path: str, language: str) -> ParseResult:
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return ParseResult(parse_error=f"Unable to read: {exc}")
        if path.name in GRADLE_NAMES:
            parser: StructuralParser = self._kotlin
        elif path.name in POM_NAMES:
            parser = self._java
        elif is_dotnet_project_path(relative_path):
            parser = self._csharp
        elif path.name in {"go.mod", "go.work"}:
            parser = self._go_manifest
        elif path.suffix.lower() in CONFIG_INTELLIGENCE_EXTENSIONS:
            parser = self._config
        else:
            parser = self._by_language.get(language, self._plain)
        try:
            return parser.parse(path, relative_path, source)
        except (RecursionError, MemoryError) as exc:
            return ParseResult(
                parse_error=f"{type(exc).__name__}: {exc}",
                summary="Source (parser resource error; indexed as file only)",
            )


__all__ = ["ParserRegistry", "StructuralParser"]
