"""Bounded Kotlin declaration and literal Gradle extraction; no target execution."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from repomind.models import EdgeCandidate, ImportRecord, ParseResult, Symbol

KOTLIN_REVISION = "Kotlin v1.3 "
MAX_SOURCE = 256_000
MAX_TOKENS = 40_000
MAX_DEPTH = 128
MAX_RECORDS = 2_048
IDENTIFIER = re.compile(r"[^\W\d]\w*\Z")
GRADLE_NAMES = frozenset(
    {"build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}
)
KEYWORDS = frozenset(
    [
        "package",
        "import",
        "as",
        "class",
        "interface",
        "object",
        "fun",
        "val",
        "var",
        "if",
        "else",
        "for",
        "while",
        "when",
        "return",
        "throw",
        "try",
        "catch",
        "finally",
        "null",
        "true",
        "false",
        "this",
        "super",
        "is",
        "in",
        "by",
        "get",
        "set",
        "constructor",
        "init",
        "typealias",
        "where",
        "data",
        "sealed",
        "enum",
        "annotation",
        "companion",
        "public",
        "private",
        "protected",
        "internal",
        "open",
        "override",
        "suspend",
        "inline",
        "operator",
        "infix",
        "actual",
        "expect",
        "const",
        "lateinit",
        "tailrec",
        "external",
        "abstract",
        "final",
        "reified",
        "out",
        "vararg",
        "noinline",
        "crossinline",
        "dynamic",
        "typeof",
        "break",
        "continue",
        "do",
        "lock",
    ]
)


def is_kotlin_path(path: str) -> bool:
    return path.lower().endswith((".kt", ".kts")) or PurePosixPath(path).name in GRADLE_NAMES


class Unsupported(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    line: int
    offset: int
    kind: str = "code"


def string_end(source: str, start: int, depth: int = 0) -> int:
    if depth > MAX_DEPTH:
        raise Unsupported("Kotlin string template depth exceeded")
    delimiter = '"""' if source.startswith('"""', start) else source[start]
    i = start + len(delimiter)
    while i < len(source):
        if source.startswith(delimiter, i):
            return i + len(delimiter)
        if len(delimiter) == 1 and source[i] == "\n":
            raise Unsupported("Unterminated Kotlin literal")
        if len(delimiter) == 1 and source[i] == "\\":
            i += 2
            continue
        if delimiter != "'" and source.startswith("${", i):
            nesting = 1
            i += 2
            while i < len(source) and nesting:
                if source.startswith("//", i):
                    end = source.find("\n", i)
                    i = len(source) if end < 0 else end
                elif source.startswith("/*", i):
                    comments = 1
                    i += 2
                    while i < len(source) and comments:
                        if source.startswith("/*", i):
                            comments += 1
                            i += 2
                        elif source.startswith("*/", i):
                            comments -= 1
                            i += 2
                        else:
                            i += 1
                        if comments > MAX_DEPTH:
                            raise Unsupported("Kotlin comment depth exceeded")
                    if comments:
                        raise Unsupported("Unterminated Kotlin template comment")
                elif source[i] in {'"', "'"}:
                    i = string_end(source, i, depth + 1)
                else:
                    nesting += (source[i] == "{") - (source[i] == "}")
                    i += 1
                    if nesting > MAX_DEPTH:
                        raise Unsupported("Kotlin template delimiter depth exceeded")
            if nesting:
                raise Unsupported("Unterminated Kotlin template expression")
            continue
        i += 1
    raise Unsupported("Unterminated Kotlin literal")


def lex(source: str) -> list[Token]:
    if len(source.encode("utf-8")) > MAX_SOURCE:
        raise Unsupported("Kotlin source byte budget exceeded")
    result: list[Token] = []
    i, line = 0, 1
    while i < len(source):
        start, first_line = i, line
        ch = source[i]
        if ch.isspace():
            line += ch == "\n"
            i += 1
            continue
        if source.startswith("//", i):
            end = source.find("\n", i)
            i = len(source) if end < 0 else end
            continue
        if source.startswith("/*", i):
            depth = 1
            i += 2
            while i < len(source) and depth:
                if source.startswith("/*", i):
                    depth += 1
                    i += 2
                elif source.startswith("*/", i):
                    depth -= 1
                    i += 2
                else:
                    line += source[i] == "\n"
                    i += 1
                if depth > MAX_DEPTH:
                    raise Unsupported("Kotlin comment depth exceeded")
            if depth:
                raise Unsupported("Unterminated Kotlin comment")
            continue
        kind = "code"
        if ch in "\"'":
            i = string_end(source, i)
            kind = "string"
        elif ch == "`":
            end = source.find("`", i + 1)
            if end < 0 or "\n" in source[i:end]:
                raise Unsupported("Malformed Kotlin escaped identifier")
            i = end + 1
            kind = "identifier"
        elif ch.isalpha() or ch == "_":
            i += 1
            while i < len(source) and (source[i].isalnum() or source[i] == "_"):
                i += 1
        else:
            i += 1
        text = source[start:i]
        result.append(
            Token(text.strip("`") if kind == "identifier" else text, first_line, start, kind)
        )
        line += text.count("\n")
        if len(result) > MAX_TOKENS:
            raise Unsupported("Kotlin token budget exceeded")
    return result


def pairs(tokens: list[Token]) -> dict[int, int]:
    stack: list[tuple[str, int]] = []
    result: dict[int, int] = {}
    for i, token in enumerate(tokens):
        if token.kind == "string":
            continue
        if token.text in {"(", "[", "{"}:
            stack.append((token.text, i))
            if len(stack) > MAX_DEPTH:
                raise Unsupported("Kotlin delimiter depth exceeded")
        elif token.text in {")", "]", "}"}:
            if not stack or stack[-1][0] != {")": "(", "]": "[", "}": "{"}[token.text]:
                raise Unsupported("Unbalanced Kotlin delimiters")
            _, opening = stack.pop()
            result[opening] = i
    if stack:
        raise Unsupported("Unbalanced Kotlin delimiters")
    return result


def edge(kind: str, target: str, line: int, detail: str) -> EdgeCandidate:
    return EdgeCandidate("kotlin-" + kind, None, target, line, 0.9, f"line {line}: {detail}")


def literal(token: Token) -> str | None:
    if (
        token.kind != "string"
        or not token.text.startswith(('"', "'"))
        or token.text.startswith('"""')
    ):
        return None
    text = token.text[1:-1]
    return text if len(text) <= 500 and not any(c in text for c in "\\$\n\r\x00") else None


class KotlinParser:
    languages = frozenset({"kotlin"})

    def parse(self, path: Path, relative_path: str, source: str) -> ParseResult:
        try:
            source = source.removeprefix("\ufeff")
            tokens = lex(source)
            brackets = pairs(tokens)
            if path.name in GRADLE_NAMES:
                return self._gradle(path, tokens, brackets)
            if path.suffix.lower() == ".kts":
                return ParseResult(
                    summary=KOTLIN_REVISION + "script (file only)",
                    edges=[
                        edge("limitation", "script", 1, "General Kotlin scripts are not analyzed")
                    ],
                )
            return self._source(source, tokens, brackets)
        except Unsupported as exc:
            return ParseResult(summary=KOTLIN_REVISION + "unsupported", parse_error=str(exc))

    def _gradle(self, path: Path, tokens: list[Token], brackets: dict[int, int]) -> ParseResult:
        result = ParseResult(summary=KOTLIN_REVISION + "literal Gradle references only")
        if path.suffix == ".gradle" and any(t.kind != "string" and t.text == "/" for t in tokens):
            result.edges.append(
                edge(
                    "limitation",
                    "groovy-slashy-syntax",
                    1,
                    "Groovy slashy/dynamic syntax is not analyzed",
                )
            )
            return result
        for i, token in enumerate(tokens):
            if token.kind == "string":
                continue
            if token.text == "include" and path.name.startswith("settings.gradle"):
                if i + 1 < len(tokens) and tokens[i + 1].text == "(":
                    group = tokens[i + 2 : brackets[i + 1]]
                    values = [literal(t) for t in group if t.text != ","]
                    if values and all(
                        v and re.fullmatch(r"(?::[A-Za-z0-9_-]+)+", v) for v in values
                    ):
                        result.edges += [
                            edge("include", str(v), token.line, "literal settings include")
                            for v in values
                        ]
                    else:
                        result.edges.append(
                            edge(
                                "limitation",
                                "dynamic-settings",
                                token.line,
                                "Unresolved Gradle include",
                            )
                        )
                else:
                    end = i + 1
                    while (
                        end < len(tokens)
                        and tokens[end].line == token.line
                        and tokens[end].text != ";"
                    ):
                        end += 1
                    values = [literal(t) for t in tokens[i + 1 : end] if t.text != ","]
                    if (
                        path.suffix == ".gradle"
                        and values
                        and all(v and re.fullmatch(r"(?::[A-Za-z0-9_-]+)+", v) for v in values)
                    ):
                        result.edges.extend(
                            edge("include", str(v), token.line, "literal Groovy settings include")
                            for v in values
                        )
                    else:
                        result.edges.append(
                            edge(
                                "limitation",
                                "dynamic-settings",
                                token.line,
                                "Unresolved Gradle include syntax",
                            )
                        )
            elif token.text == "project" and i + 3 < len(tokens) and tokens[i + 1].text == "(":
                end = brackets[i + 1]
                value = literal(tokens[i + 2]) if end == i + 3 else None
                if value and re.fullmatch(r"(?::[A-Za-z0-9_-]+)+", value):
                    if end + 2 < len(tokens) and tokens[end + 1].text == ".":
                        result.edges.append(
                            edge(
                                "limitation",
                                "project-mapping",
                                token.line,
                                "Custom project mapping is unsupported",
                            )
                        )
                    elif not path.name.startswith("settings.gradle"):
                        config = (
                            tokens[i - 2].text
                            if i >= 2 and tokens[i - 1].text == "("
                            else tokens[i - 1].text
                            if i
                            else ""
                        )
                        if config in {
                            "api",
                            "implementation",
                            "compileOnly",
                            "testImplementation",
                            "androidTestImplementation",
                        }:
                            kind = (
                                "unit-project"
                                if config == "testImplementation"
                                else "instrumentation-project"
                                if config == "androidTestImplementation"
                                else "project"
                            )
                            result.edges.append(
                                edge(
                                    kind, value, token.line, "literal local dependency in " + config
                                )
                            )
            elif (
                token.text == "namespace"
                and i + 2 < len(tokens)
                and tokens[i + 1].text in {"=", "("}
            ):
                value = literal(tokens[i + 2])
                if value and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", value):
                    result.edges.append(
                        edge("namespace", value, token.line, "literal Android namespace")
                    )
        if len(result.edges) > MAX_RECORDS:
            raise Unsupported("Kotlin Gradle record budget exceeded")
        return result

    def _source(self, source: str, tokens: list[Token], brackets: dict[int, int]) -> ParseResult:
        result = ParseResult(summary=KOTLIN_REVISION + "bounded static declarations")
        package = ""
        excluded: set[int] = set()
        for i, t in enumerate(tokens):
            if t.kind == "string" or t.text not in {"package", "import"}:
                continue
            end = i + 1
            while end < len(tokens) and tokens[end].line == t.line and tokens[end].text != ";":
                end += 1
            parts = tokens[i + 1 : end]
            excluded.update(range(i, end))
            if t.text == "package":
                value = "".join(p.text for p in parts)
                if package or not re.fullmatch(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*", value):
                    raise Unsupported("Malformed or duplicate Kotlin package")
                package = value
            else:
                texts = [p.text for p in parts]
                alias = None
                if "as" in texts:
                    at = texts.index("as")
                    if at != len(texts) - 2 or not IDENTIFIER.fullmatch(texts[-1]):
                        raise Unsupported("Malformed Kotlin import alias")
                    alias = texts[-1]
                    texts = texts[:at]
                value = "".join(texts)
                if not re.fullmatch(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*(?:\.\*)?", value):
                    raise Unsupported("Malformed Kotlin import")
                result.imports.append(ImportRecord(value, value.rsplit(".", 1)[-1], alias, t.line))
        result.edges.append(
            edge("package", package, 1, "Kotlin package declaration or default package")
        )
        if any(t.kind == "string" and "${" in t.text for t in tokens):
            result.edges.append(
                edge(
                    "limitation",
                    "template-expressions",
                    1,
                    "String template expressions are skipped, not resolved",
                )
            )
        declarations: list[tuple[int, int, int, str, str, str]] = []
        declaration_names: set[int] = set()
        for i, token in enumerate(tokens):
            if i in excluded or token.kind == "string":
                continue
            if token.text in {"typealias", "expect", "actual", "context"}:
                result.edges.append(
                    edge(
                        "limitation",
                        token.text,
                        token.line,
                        "Compiler/multiplatform semantics are not resolved",
                    )
                )
            if token.text not in {"class", "interface", "object", "fun", "val", "var"}:
                continue
            if i and tokens[i - 1].text in {".", ":"}:
                continue
            kind = {"fun": "function", "val": "property", "var": "property"}.get(
                token.text, token.text
            )
            name_i = i + 1
            if token.text == "fun":
                if name_i < len(tokens) and tokens[name_i].text == "interface":
                    continue
                angle = 0
                while name_i < min(len(tokens), i + 256):
                    text = tokens[name_i].text
                    angle += (text == "<") - (text == ">")
                    if text == "(" and angle == 0:
                        break
                    name_i += 1
                name_i -= 1
                if any(t.text == "." for t in tokens[i + 1 : name_i]):
                    kind = "extension-function"
            elif (
                token.text == "object"
                and name_i < len(tokens)
                and tokens[name_i].text in {"{", ":"}
            ):
                if i and tokens[i - 1].text == "companion":
                    name_i = i - 1
                else:
                    continue  # anonymous object
            if (
                name_i >= len(tokens)
                or not IDENTIFIER.fullmatch(tokens[name_i].text)
                or tokens[name_i].text in KEYWORDS - {"companion"}
            ):
                result.edges.append(
                    edge("limitation", "declaration", token.line, "Unresolved declaration header")
                )
                continue
            name = "Companion" if name_i == i - 1 else tokens[name_i].text
            declaration_names.add(name_i)
            j = max(i + 1, name_i + 1)
            body, end = -1, name_i
            while j < min(len(tokens), i + 2048):
                t = tokens[j]
                if t.text in {";", "}"} or (
                    t.line > tokens[end].line and t.text not in {"{", ":", "where", ".", "?", ","}
                ):
                    break
                if t.text == "{" and kind != "property":
                    body, end = j, brackets[j]
                    break
                if t.text == "=":
                    end = j
                    break
                end = j
                if j in brackets:
                    end = brackets[j]
                    j = end
                j += 1
            header_start = i
            while (
                header_start > 0
                and tokens[header_start - 1].line == token.line
                and tokens[header_start - 1].text in KEYWORDS
            ):
                header_start -= 1
            declarations.append(
                (
                    i,
                    body,
                    end,
                    name,
                    kind,
                    source[
                        tokens[header_start].offset : tokens[
                            max(i, end if body < 0 else body)
                        ].offset
                    ][:512].strip(),
                )
            )
            if len(declarations) > MAX_RECORDS:
                raise Unsupported("Kotlin declaration budget exceeded")
        qualified: dict[int, str] = {}
        owned_bodies = {body for _, body, _, _, _, _ in declarations if body >= 0}
        for i, _body, end, name, kind, signature in declarations:
            enclosing = [
                (a, b, c)
                for a, b, c, _, k, _ in declarations
                if a < i <= c and (b >= 0 or k in {"class", "interface", "object"})
            ]
            parent_i = max(enclosing)[0] if enclosing else None
            parent = qualified.get(parent_i) if parent_i is not None else None
            anonymous = next(
                (
                    opening
                    for opening, closing in brackets.items()
                    if tokens[opening].text == "{"
                    and opening < i < closing
                    and opening not in owned_bodies
                ),
                None,
            )
            prefix = parent or package
            if anonymous is not None:
                prefix = ".".join(filter(None, (prefix, f"<local@{tokens[anonymous].line}>")))
            qname = ".".join(filter(None, (prefix, name)))
            qualified[i] = qname
            result.symbols.append(
                Symbol(
                    name,
                    qname,
                    kind,
                    signature or f"{kind} {name}",
                    tokens[i].line,
                    tokens[end].line,
                    anonymous is None
                    and not any(
                        t.text == "private"
                        for t in tokens[max(0, i - 3) : i]
                        if t.line == tokens[i].line
                    ),
                    parent,
                )
            )
        test_names = {
            str(imp.alias or imp.name)
            for imp in result.imports
            if imp.module in {"org.junit.Test", "org.junit.jupiter.api.Test", "kotlin.test.Test"}
        }
        for i, t in enumerate(tokens[:-1]):
            if t.text == "@":
                end = i + 2
                annotation = tokens[i + 1].text
                while (
                    end + 1 < len(tokens)
                    and tokens[end].text == "."
                    and IDENTIFIER.fullmatch(tokens[end + 1].text)
                ):
                    annotation += "." + tokens[end + 1].text
                    end += 2
                if annotation in test_names or annotation in {
                    "org.junit.Test",
                    "org.junit.jupiter.api.Test",
                    "kotlin.test.Test",
                }:
                    result.edges.append(
                        edge(
                            "test-annotation",
                            annotation,
                            t.line,
                            "import-bound or qualified JUnit/kotlin.test annotation",
                        )
                    )
        if any(
            t.text == "R"
            and (i in declaration_names or i + 1 < len(tokens) and tokens[i + 1].text == ":")
            for i, t in enumerate(tokens)
        ):
            result.edges.append(
                edge(
                    "limitation",
                    "resource-shadow",
                    1,
                    "Local declaration or parameter shadows Android R",
                )
            )
        # References are identifiers with lexical evidence, not inferred dynamic calls.
        seen: set[str] = set()
        for i, t in enumerate(tokens):
            if (
                i in excluded
                or i in declaration_names
                or t.kind == "string"
                or not IDENTIFIER.fullmatch(t.text)
                or t.text in KEYWORDS
            ):
                continue
            if i and tokens[i - 1].text == ".":
                continue
            name = t.text
            j = i + 1
            while (
                j + 1 < len(tokens)
                and tokens[j].text == "."
                and IDENTIFIER.fullmatch(tokens[j + 1].text)
            ):
                name += "." + tokens[j + 1].text
                j += 2
            if name.startswith("R.") and name.count(".") == 2:
                result.edges.append(
                    edge(
                        "resource",
                        name[2:].replace(".", "/"),
                        t.line,
                        "literal unqualified Android R reference",
                    )
                )
            elif name not in seen:
                seen.add(name)
                result.edges.append(
                    edge(
                        "use",
                        name,
                        t.line,
                        "lexical Kotlin identifier reference; no type inference",
                    )
                )
            if len(result.edges) > MAX_RECORDS:
                raise Unsupported("Kotlin reference budget exceeded")
        return result
