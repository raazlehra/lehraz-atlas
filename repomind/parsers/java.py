"""Bounded Java declaration and literal Maven pom.xml extraction; no target execution."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from repomind.models import EdgeCandidate, ImportRecord, ParseResult, Symbol

JAVA_REVISION = "Java v1.0 "
MAX_SOURCE = 256_000
MAX_TOKENS = 40_000
MAX_DEPTH = 128
MAX_RECORDS = 2_048
MAX_XML_ELEMENTS = 10_000
IDENTIFIER = re.compile(r"[^\W\d]\w*\Z")
POM_NAMES = frozenset({"pom.xml"})
_XML_UNSAFE_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY|ELEMENT|ATTLIST)\b", re.IGNORECASE)

KEYWORDS = frozenset(
    {
        "abstract",
        "assert",
        "boolean",
        "break",
        "byte",
        "case",
        "catch",
        "char",
        "class",
        "const",
        "continue",
        "default",
        "do",
        "double",
        "else",
        "enum",
        "extends",
        "final",
        "finally",
        "float",
        "for",
        "goto",
        "if",
        "implements",
        "import",
        "instanceof",
        "int",
        "interface",
        "long",
        "native",
        "new",
        "null",
        "package",
        "private",
        "protected",
        "public",
        "record",
        "return",
        "sealed",
        "short",
        "static",
        "strictfp",
        "super",
        "switch",
        "synchronized",
        "this",
        "throw",
        "throws",
        "transient",
        "true",
        "false",
        "try",
        "var",
        "void",
        "volatile",
        "while",
        "yield",
        "permits",
        "non-sealed",
    }
)

_TYPE_KEYWORDS = frozenset({"class", "interface", "enum", "record"})
_TEST_ANNOTATIONS = frozenset(
    {
        "Test",
        "ParameterizedTest",
        "RepeatedTest",
        "TestFactory",
        "TestTemplate",
        "org.junit.Test",
        "org.junit.jupiter.api.Test",
        "org.junit.jupiter.params.ParameterizedTest",
        "org.junit.jupiter.api.RepeatedTest",
        "org.junit.jupiter.api.TestFactory",
        "org.junit.jupiter.api.TestTemplate",
        "org.testng.annotations.Test",
    }
)
_JUNIT_TESTNG_PREFIXES = (
    "org.junit.",
    "org.testng.",
)


def is_java_path(path: str) -> bool:
    lower = path.lower()
    return lower.endswith(".java") or PurePosixPath(path.replace("\\", "/")).name in POM_NAMES


class Unsupported(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    line: int
    offset: int
    kind: str = "code"


def _string_end(source: str, start: int) -> int:
    if source.startswith('"""', start):
        end = source.find('"""', start + 3)
        if end == -1:
            raise Unsupported("Unterminated Java text block")
        return end + 3
    quote = source[start]
    i = start + 1
    while i < len(source):
        ch = source[i]
        if ch == quote:
            return i + 1
        if ch == "\n":
            raise Unsupported("Unterminated Java literal")
        if ch == "\\":
            i += 2
            continue
        i += 1
    raise Unsupported("Unterminated Java literal")


def _tokenize(source: str) -> list[Token]:
    if len(source.encode("utf-8", errors="replace")) > MAX_SOURCE:
        raise Unsupported("Java source exceeds size cap")
    tokens: list[Token] = []
    i = 0
    line = 1
    n = len(source)
    while i < n:
        ch = source[i]
        if ch in " \t\r\f":
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue
        if source.startswith("//", i):
            nl = source.find("\n", i + 2)
            i = n if nl == -1 else nl
            continue
        if source.startswith("/*", i):
            end = source.find("*/", i + 2)
            if end == -1:
                raise Unsupported("Unterminated Java block comment")
            line += source.count("\n", i, end + 2)
            i = end + 2
            continue
        if ch in ('"', "'"):
            end = _string_end(source, i)
            tokens.append(Token('""', line, i, "string"))
            line += source.count("\n", i, end)
            i = end
            continue
        if ch == "@" or ch == "." or ch in "{}()[];,<>=+-*/%!&|^~?:":
            if source.startswith("::", i):
                tokens.append(Token("::", line, i))
                i += 2
            else:
                tokens.append(Token(ch, line, i))
                i += 1
        elif ch.isdigit():
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] in "._"):
                j += 1
            tokens.append(Token(source[i:j], line, i, "number"))
            i = j
        elif ch.isalpha() or ch in "_$":
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] in "_$"):
                j += 1
            tokens.append(Token(source[i:j], line, i, "identifier"))
            i = j
        else:
            i += 1
            continue
        if len(tokens) > MAX_TOKENS:
            raise Unsupported("Java token limit exceeded")
    return tokens


def _bounded_header(source: str, start: int, end: int) -> str:
    text = re.sub(r"\s+", " ", source[start:end]).strip()
    return text[:512]


def _skip_balanced(tokens: list[Token], index: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    n = len(tokens)
    while index < n:
        t = tokens[index].text
        if t == open_ch:
            depth += 1
            if depth > MAX_DEPTH:
                raise Unsupported("Java nesting depth exceeded")
        elif t == close_ch:
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise Unsupported(f"Unbalanced {open_ch}{close_ch} in Java source")


def _read_dotted(tokens: list[Token], index: int) -> tuple[str, int]:
    parts: list[str] = []
    n = len(tokens)
    while index < n:
        tok = tokens[index]
        if tok.kind != "identifier" and tok.text != "*":
            break
        parts.append(tok.text)
        index += 1
        if index < n and tokens[index].text == ".":
            index += 1
        else:
            break
    return ".".join(parts), index


def _skip_annotations(tokens: list[Token], index: int) -> tuple[list[str], int]:
    annotations: list[str] = []
    n = len(tokens)
    while index < n and tokens[index].text == "@":
        if index + 1 < n and tokens[index + 1].text == "interface":
            break
        index += 1
        name, index = _read_dotted(tokens, index)
        if name:
            annotations.append(name)
        if index < n and tokens[index].text == "(":
            index = _skip_balanced(tokens, index, "(", ")")
    return annotations, index


def _is_test_annotation(name: str, imports: list[ImportRecord]) -> bool:
    if name in _TEST_ANNOTATIONS:
        return True
    short = name.rsplit(".", 1)[-1]
    if short not in {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}:
        return False
    for imp in imports:
        if imp.module.startswith(_JUNIT_TESTNG_PREFIXES) and (
            imp.module.endswith("." + short) or imp.module.endswith(".*")
        ):
            return True
    return False


def _add_edge(result: ParseResult, edge: EdgeCandidate) -> None:
    if len(result.edges) < MAX_RECORDS:
        result.edges.append(edge)


def _add_symbol(result: ParseResult, symbol: Symbol) -> None:
    if len(result.symbols) < MAX_RECORDS:
        result.symbols.append(symbol)


def _parse_module_info(tokens: list[Token], source: str, result: ParseResult) -> ParseResult:
    n = len(tokens)
    i = 0
    while i < n and tokens[i].text != "module":
        i += 1
    if i >= n:
        return result
    start_offset = tokens[max(0, i - 1 if i > 0 and tokens[i - 1].text == "open" else i)].offset
    start_line = tokens[i].line
    i += 1
    mod_name, i = _read_dotted(tokens, i)
    if not mod_name or i >= n or tokens[i].text != "{":
        raise Unsupported("Unsupported module-info.java syntax")
    end_idx = _skip_balanced(tokens, i, "{", "}")
    end_line = tokens[end_idx - 1].line
    _add_symbol(
        result,
        Symbol(
            name=mod_name,
            qualified_name=mod_name,
            kind="module",
            signature=_bounded_header(source, start_offset, tokens[i].offset),
            line_start=start_line,
            line_end=end_line,
            exported=True,
        ),
    )
    j = i + 1
    while j < end_idx - 1:
        kw = tokens[j].text
        if kw in {"requires", "exports", "opens", "uses", "provides"}:
            stmt_line = tokens[j].line
            j += 1
            if kw == "requires" and j < end_idx - 1 and tokens[j].text in {"transitive", "static"}:
                j += 1
            target, j = _read_dotted(tokens, j)
            if target:
                if kw == "requires":
                    _add_edge(
                        result,
                        EdgeCandidate("java-module-requires", mod_name, target, stmt_line, 0.9, f"requires {target}"),
                    )
                elif kw in {"exports", "opens"}:
                    _add_edge(
                        result,
                        EdgeCandidate("java-module-exports", mod_name, target, stmt_line, 0.85, f"{kw} {target}"),
                    )
            while j < end_idx - 1 and tokens[j].text != ";":
                j += 1
        j += 1
    result.summary = f"{JAVA_REVISION}module {mod_name} ({len(result.edges)} directives)"
    return result


def _scan_body_references(
    tokens: list[Token],
    start: int,
    end: int,
    owner: str,
    result: ParseResult,
) -> None:
    static_names = {imp.name for imp in result.imports if imp.alias == "static" and imp.name and imp.name != "*"}
    i = start
    seen: set[tuple[str, int]] = set()
    while i < end:
        tok = tokens[i]
        if (
            tok.kind == "identifier"
            and tok.text not in KEYWORDS
            and (tok.text[0].isupper() or tok.text in static_names)
        ):
            key = (tok.text, tok.line)
            if key not in seen:
                seen.add(key)
                _add_edge(
                    result,
                    EdgeCandidate("java-reference", owner, tok.text, tok.line, 0.7, f"ref {tok.text}"),
                )
        i += 1


def _parse_block(
    tokens: list[Token],
    start: int,
    end: int,
    parent: str | None,
    parent_short: str | None,
    source: str,
    result: ParseResult,
    relative_path: str,
    depth: int,
) -> None:
    if depth > MAX_DEPTH:
        raise Unsupported("Java block nesting depth exceeded")
    i = start
    while i < end:
        ann_start = i
        annotations, i = _skip_annotations(tokens, i)
        if annotations and i > ann_start:
            _scan_body_references(tokens, ann_start, i, parent or relative_path, result)
        for ann in annotations:
            if _is_test_annotation(ann, result.imports):
                _add_edge(
                    result,
                    EdgeCandidate("java-test-annotation", relative_path, ann, tokens[min(i, end - 1)].line, 1.0, f"@{ann}"),
                )
        if i >= end:
            break
        if tokens[i].text == ";":
            i += 1
            continue
        if tokens[i].text == "{" or (tokens[i].text == "static" and i + 1 < end and tokens[i + 1].text == "{"):
            brace = i if tokens[i].text == "{" else i + 1
            block_end = _skip_balanced(tokens, brace, "{", "}")
            _scan_body_references(tokens, brace + 1, block_end - 1, parent or relative_path, result)
            i = block_end
            continue

        stmt_start = i
        # Detect @interface annotation declaration
        if tokens[i].text == "@" and i + 1 < end and tokens[i + 1].text == "interface":
            kw_idx = i + 1
            kind = "annotation"
        else:
            # Scan modifiers up to type keyword, constructor, method, or field terminator
            j = i
            kind = ""
            kw_idx = -1
            while j < end and tokens[j].text not in {"{", ";", "("}:
                if tokens[j].text == "@" and j + 1 < end and tokens[j + 1].text == "interface":
                    kind = "annotation"
                    kw_idx = j + 1
                    break
                if tokens[j].text in _TYPE_KEYWORDS:
                    kind = tokens[j].text
                    kw_idx = j
                    break
                j += 1

        if kw_idx != -1:
            name_idx = kw_idx + 1
            if name_idx < end and tokens[name_idx].kind == "identifier":
                name = tokens[name_idx].text
                qname = f"{parent}.{name}" if parent else name
                # Find opening brace of type body
                b = name_idx + 1
                while b < end and tokens[b].text not in {"{", ";"}:
                    if tokens[b].text == "(":
                        b = _skip_balanced(tokens, b, "(", ")")
                    else:
                        b += 1
                if b < end and tokens[b].text == "{":
                    body_end = _skip_balanced(tokens, b, "{", "}")
                    _add_symbol(
                        result,
                        Symbol(
                            name=name,
                            qualified_name=qname,
                            kind=kind,
                            signature=_bounded_header(source, tokens[stmt_start].offset, tokens[b].offset),
                            line_start=tokens[stmt_start].line,
                            line_end=tokens[body_end - 1].line,
                            exported=True,
                            parent=parent,
                        ),
                    )
                    _parse_block(tokens, b + 1, body_end - 1, qname, name, source, result, relative_path, depth + 1)
                    i = body_end
                    continue
                i = b + 1
                continue

        # Not a type declaration: could be method, constructor, or field
        # Find first top-level '(' or ';' or '{' or '=' before ';'/'{'
        j = i
        paren_idx = -1
        while j < end and tokens[j].text not in {";", "{"}:
            if tokens[j].text == "<":
                # Skip generic type args if balanced
                k = j + 1
                gdepth = 1
                while k < end and gdepth > 0:
                    if tokens[k].text == "<":
                        gdepth += 1
                    elif tokens[k].text == ">":
                        gdepth -= 1
                    elif tokens[k].text in {";", "{", "}"}:
                        break
                    k += 1
                if gdepth == 0:
                    j = k
                    continue
            if tokens[j].text == "(" and paren_idx == -1:
                paren_idx = j
                j = _skip_balanced(tokens, j, "(", ")")
                continue
            if tokens[j].text == "=":
                break
            j += 1

        if paren_idx > stmt_start and tokens[paren_idx - 1].kind == "identifier":
            # Method or constructor!
            m_name = tokens[paren_idx - 1].text
            is_ctor = parent_short is not None and m_name == parent_short
            m_kind = "constructor" if is_ctor else "method"
            m_qname = f"{parent}.{m_name}" if parent else m_name
            after_paren = _skip_balanced(tokens, paren_idx, "(", ")")
            # Advance to '{' or ';'
            k = after_paren
            while k < end and tokens[k].text not in {"{", ";"}:
                k += 1
            if k < end and tokens[k].text == "{":
                m_end = _skip_balanced(tokens, k, "{", "}")
                _add_symbol(
                    result,
                    Symbol(
                        name=m_name,
                        qualified_name=m_qname,
                        kind=m_kind,
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[k].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[m_end - 1].line,
                        exported=True,
                        parent=parent,
                    ),
                )
                _scan_body_references(tokens, paren_idx, after_paren, m_qname, result)
                _scan_body_references(tokens, k + 1, m_end - 1, m_qname, result)
                i = m_end
                continue
            if k < end and tokens[k].text == ";":
                _add_symbol(
                    result,
                    Symbol(
                        name=m_name,
                        qualified_name=m_qname,
                        kind=m_kind,
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[k].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[k].line,
                        exported=True,
                        parent=parent,
                    ),
                )
                i = k + 1
                continue

        # Field or other statement: advance to ';' or '{'
        k = i
        field_name: str | None = None
        while k < end and tokens[k].text not in {";", "{"}:
            if tokens[k].text == "=" and field_name is None and k > i and tokens[k - 1].kind == "identifier":
                field_name = tokens[k - 1].text
            if tokens[k].text == "(":
                k = _skip_balanced(tokens, k, "(", ")")
                continue
            k += 1
        if k < end and tokens[k].text == ";":
            if field_name is None and k > i and tokens[k - 1].kind == "identifier":
                field_name = tokens[k - 1].text
            if parent and field_name and field_name not in KEYWORDS:
                fqname = f"{parent}.{field_name}"
                _add_symbol(
                    result,
                    Symbol(
                        name=field_name,
                        qualified_name=fqname,
                        kind="field",
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[k].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[k].line,
                        exported=True,
                        parent=parent,
                    ),
                )
            _scan_body_references(tokens, stmt_start, k, parent or relative_path, result)
            i = k + 1
        elif k < end and tokens[k].text == "{":
            b_end = _skip_balanced(tokens, k, "{", "}")
            _scan_body_references(tokens, k + 1, b_end - 1, parent or relative_path, result)
            i = b_end
        else:
            i = k + 1


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_pom_xml(relative_path: str, source: str) -> ParseResult:
    result = ParseResult()
    if len(source) > MAX_SOURCE:
        return ParseResult(parse_error="Maven pom.xml exceeds source cap", summary=f"{JAVA_REVISION}pom.xml oversized")
    if _XML_UNSAFE_DECL_RE.search(source):
        return ParseResult(
            parse_error="Unsafe XML declaration rejected",
            summary=f"{JAVA_REVISION}pom.xml rejected",
        )
    try:
        root = ET.fromstring(source)
    except ET.ParseError as exc:
        return ParseResult(parse_error=f"XMLParseError: {exc}", summary=f"{JAVA_REVISION}malformed pom.xml")

    for elem_count, _ in enumerate(root.iter(), start=1):
        if elem_count > MAX_XML_ELEMENTS:
            return ParseResult(
                parse_error="Maven pom.xml exceeds element cap",
                summary=f"{JAVA_REVISION}pom.xml oversized",
            )

    group_id = ""
    artifact_id = ""
    parent_group = ""
    parent_rel = "../pom.xml"
    has_parent = False
    modules: list[str] = []
    deps: list[tuple[str, str, str]] = []

    for child in root:
        tag = _strip_ns(child.tag)
        text = (child.text or "").strip()
        if tag == "groupId" and text:
            group_id = text
        elif tag == "artifactId" and text:
            artifact_id = text
        elif tag == "parent":
            has_parent = True
            for p_child in child:
                ptag = _strip_ns(p_child.tag)
                ptext = (p_child.text or "").strip()
                if ptag == "groupId" and ptext:
                    parent_group = ptext
                elif ptag == "relativePath" and ptext:
                    parent_rel = ptext
        elif tag == "modules":
            for m_child in child:
                if _strip_ns(m_child.tag) == "module":
                    mtext = (m_child.text or "").strip()
                    if mtext:
                        modules.append(mtext)
        elif tag == "dependencies":
            for d_child in child:
                if _strip_ns(d_child.tag) == "dependency":
                    dg = da = dscope = ""
                    for dc in d_child:
                        dctag = _strip_ns(dc.tag)
                        dctext = (dc.text or "").strip()
                        if dctag == "groupId":
                            dg = dctext
                        elif dctag == "artifactId":
                            da = dctext
                        elif dctag == "scope":
                            dscope = dctext
                    if da:
                        deps.append((dg, da, dscope or "compile"))

    effective_group = group_id or parent_group
    if effective_group and artifact_id:
        _add_edge(
            result,
            EdgeCandidate(
                "java-maven-coord",
                relative_path,
                f"{effective_group}:{artifact_id}",
                1,
                1.0,
                f"maven {effective_group}:{artifact_id}",
            ),
        )
    if has_parent and parent_rel:
        _add_edge(
            result,
            EdgeCandidate("java-maven-parent", relative_path, parent_rel, 1, 0.9, f"parent {parent_rel}"),
        )
    for mod in modules[:MAX_RECORDS]:
        _add_edge(
            result,
            EdgeCandidate("java-maven-module", relative_path, mod, 1, 0.9, f"module {mod}"),
        )
    for dg, da, dscope in deps[:MAX_RECORDS]:
        coord = f"{dg}:{da}" if dg else da
        _add_edge(
            result,
            EdgeCandidate("java-maven-dep", dscope, coord, 1, 0.85, f"dependency {coord} ({dscope})"),
        )
    result.summary = f"{JAVA_REVISION}Maven pom ({len(modules)} modules, {len(deps)} dependencies)"
    return result


class JavaParser:
    languages = frozenset({"java"})

    def parse(self, path: Path, relative_path: str, source: str) -> ParseResult:
        if path.name == "pom.xml":
            return _parse_pom_xml(relative_path, source)
        result = ParseResult()
        try:
            tokens = _tokenize(source)
            if path.name == "module-info.java":
                return _parse_module_info(tokens, source, result)
            n = len(tokens)
            i = 0
            # Package declaration
            _, i = _skip_annotations(tokens, i)
            if i < n and tokens[i].text == "package":
                pkg_line = tokens[i].line
                i += 1
                pkg, i = _read_dotted(tokens, i)
                if pkg:
                    _add_edge(
                        result,
                        EdgeCandidate("java-package", relative_path, pkg, pkg_line, 1.0, f"package {pkg}"),
                    )
                if i < n and tokens[i].text == ";":
                    i += 1
            # Import declarations
            while i < n:
                if tokens[i].text != "import":
                    break
                imp_line = tokens[i].line
                i += 1
                is_static = False
                if i < n and tokens[i].text == "static":
                    is_static = True
                    i += 1
                module, i = _read_dotted(tokens, i)
                if module:
                    imported_name = "*" if module.endswith(".*") else module.rsplit(".", 1)[-1]
                    alias = "static" if is_static else None
                    result.imports.append(ImportRecord(module, imported_name, alias, imp_line))
                if i < n and tokens[i].text == ";":
                    i += 1
            _parse_block(tokens, i, n, None, None, source, result, relative_path, 0)
            result.summary = f"{JAVA_REVISION}{len(result.symbols)} symbols, {len(result.imports)} imports"
            return result
        except Unsupported as exc:
            return ParseResult(
                parse_error=str(exc),
                summary=f"{JAVA_REVISION}unsupported ({exc})",
            )
