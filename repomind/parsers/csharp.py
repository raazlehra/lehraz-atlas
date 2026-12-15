"""Bounded C# declaration and literal .NET project (.csproj/.sln/.slnx/props/targets) extraction."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from repomind.models import EdgeCandidate, ImportRecord, ParseResult, Symbol

CSHARP_REVISION = "CSharp v1.0 "
MAX_SOURCE = 256_000
MAX_TOKENS = 40_000
MAX_DEPTH = 128
MAX_RECORDS = 2_048
MAX_XML_ELEMENTS = 10_000
_XML_UNSAFE_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY|ELEMENT|ATTLIST)\b", re.IGNORECASE)

DOTNET_PROJECT_EXTENSIONS = frozenset({".csproj", ".sln", ".slnx", ".props", ".targets"})
DOTNET_SPECIAL_NAMES = frozenset(
    {"Directory.Build.props", "Directory.Build.targets", "Directory.Packages.props"}
)

KEYWORDS = frozenset(
    {
        "abstract",
        "as",
        "async",
        "await",
        "base",
        "bool",
        "break",
        "byte",
        "case",
        "catch",
        "char",
        "checked",
        "class",
        "const",
        "continue",
        "decimal",
        "default",
        "delegate",
        "do",
        "double",
        "else",
        "enum",
        "event",
        "explicit",
        "extern",
        "false",
        "file",
        "finally",
        "fixed",
        "float",
        "for",
        "foreach",
        "get",
        "global",
        "goto",
        "if",
        "implicit",
        "in",
        "init",
        "int",
        "interface",
        "internal",
        "is",
        "lock",
        "long",
        "namespace",
        "new",
        "nint",
        "nuint",
        "null",
        "object",
        "operator",
        "out",
        "override",
        "params",
        "partial",
        "private",
        "protected",
        "public",
        "readonly",
        "record",
        "ref",
        "required",
        "return",
        "sbyte",
        "scoped",
        "sealed",
        "set",
        "short",
        "sizeof",
        "stackalloc",
        "static",
        "string",
        "struct",
        "switch",
        "this",
        "throw",
        "true",
        "try",
        "typeof",
        "uint",
        "ulong",
        "unchecked",
        "unsafe",
        "ushort",
        "using",
        "var",
        "virtual",
        "void",
        "volatile",
        "when",
        "where",
        "while",
        "with",
        "yield",
    }
)

_TYPE_KEYWORDS = frozenset({"class", "interface", "struct", "enum", "record"})
_TEST_ATTRIBUTES = frozenset(
    {
        "Fact",
        "Theory",
        "Test",
        "TestCase",
        "TestMethod",
        "DataTestMethod",
        "Xunit.Fact",
        "Xunit.Theory",
        "NUnit.Framework.Test",
        "NUnit.Framework.TestCase",
        "Microsoft.VisualStudio.TestTools.UnitTesting.TestMethod",
        "Microsoft.VisualStudio.TestTools.UnitTesting.DataTestMethod",
    }
)
_SLN_PROJECT_RE = re.compile(
    r'Project\(\s*"\{[^}]+\}"\s*\)\s*=\s*"(?P<name>[^"]+)"\s*,\s*"(?P<path>[^"]+)"\s*,'
)


def is_dotnet_project_path(path: str) -> bool:
    p = PurePosixPath(path.replace("\\", "/"))
    return p.suffix.lower() in DOTNET_PROJECT_EXTENSIONS or p.name in DOTNET_SPECIAL_NAMES


def is_csharp_path(path: str) -> bool:
    return path.lower().endswith(".cs") or is_dotnet_project_path(path)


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
            raise Unsupported("Unterminated C# raw string literal")
        return end + 3
    if source.startswith('@"', start) or source.startswith('$@"', start) or source.startswith('@$"', start):
        q_idx = source.index('"', start)
        i = q_idx + 1
        while i < len(source):
            if source[i] == '"':
                if i + 1 < len(source) and source[i + 1] == '"':
                    i += 2
                    continue
                return i + 1
            i += 1
        raise Unsupported("Unterminated C# verbatim string")
    quote = source[start]
    i = start + 1
    while i < len(source):
        ch = source[i]
        if ch == quote:
            return i + 1
        if ch == "\n":
            raise Unsupported("Unterminated C# literal")
        if ch == "\\":
            i += 2
            continue
        i += 1
    raise Unsupported("Unterminated C# literal")


def _tokenize(source: str) -> tuple[list[Token], bool]:
    if len(source.encode("utf-8", errors="replace")) > MAX_SOURCE:
        raise Unsupported("C# source exceeds size cap")
    tokens: list[Token] = []
    has_conditional = False
    i = 0
    line = 1
    n = len(source)
    at_line_start = True
    while i < n:
        ch = source[i]
        if ch in " \t\r\f":
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            at_line_start = True
            continue
        if at_line_start and ch == "#":
            nl = source.find("\n", i + 1)
            directive = (source[i:nl] if nl != -1 else source[i:]).strip()
            if directive.startswith("#if"):
                has_conditional = True
            i = n if nl == -1 else nl
            at_line_start = False
            continue
        at_line_start = False
        if source.startswith("//", i):
            nl = source.find("\n", i + 2)
            i = n if nl == -1 else nl
            continue
        if source.startswith("/*", i):
            end = source.find("*/", i + 2)
            if end == -1:
                raise Unsupported("Unterminated C# block comment")
            line += source.count("\n", i, end + 2)
            i = end + 2
            continue
        if (
            ch in ('"', "'")
            or source.startswith('@"', i)
            or source.startswith('$"', i)
            or source.startswith('$@"', i)
            or source.startswith('@$"', i)
        ):
            q_start = i if ch in ('"', "'") else source.index('"', i)
            end = _string_end(source, i if source.startswith('@"', i) or source.startswith('$@"', i) or source.startswith('@$"', i) else q_start)
            tokens.append(Token('""', line, i, "string"))
            line += source.count("\n", i, end)
            i = end
            continue
        if source.startswith("=>", i):
            tokens.append(Token("=>", line, i))
            i += 2
        elif source.startswith("::", i):
            tokens.append(Token("::", line, i))
            i += 2
        elif ch in "{}()[];,<>=+-*/%!&|^~?:.@":
            tokens.append(Token(ch, line, i))
            i += 1
        elif ch.isdigit():
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] in "._"):
                j += 1
            tokens.append(Token(source[i:j], line, i, "number"))
            i = j
        elif ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] == "_"):
                j += 1
            tokens.append(Token(source[i:j], line, i, "identifier"))
            i = j
        else:
            i += 1
            continue
        if len(tokens) > MAX_TOKENS:
            raise Unsupported("C# token limit exceeded")
    return tokens, has_conditional


def _bounded_header(source: str, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", source[start:end]).strip()[:512]


def _skip_balanced(tokens: list[Token], index: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    n = len(tokens)
    while index < n:
        t = tokens[index].text
        if t == open_ch:
            depth += 1
            if depth > MAX_DEPTH:
                raise Unsupported("C# nesting depth exceeded")
        elif t == close_ch:
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise Unsupported(f"Unbalanced {open_ch}{close_ch} in C# source")


def _read_dotted(tokens: list[Token], index: int) -> tuple[str, int]:
    parts: list[str] = []
    n = len(tokens)
    while index < n:
        tok = tokens[index]
        if tok.kind != "identifier":
            break
        parts.append(tok.text)
        index += 1
        if index < n and tokens[index].text == ".":
            index += 1
        else:
            break
    return ".".join(parts), index


def _add_edge(result: ParseResult, edge: EdgeCandidate) -> None:
    if len(result.edges) < MAX_RECORDS:
        result.edges.append(edge)


def _add_symbol(result: ParseResult, symbol: Symbol) -> None:
    if len(result.symbols) < MAX_RECORDS:
        result.symbols.append(symbol)


def _scan_body_references(
    tokens: list[Token],
    start: int,
    end: int,
    owner: str,
    result: ParseResult,
) -> None:
    static_names = {imp.name for imp in result.imports if imp.alias == "static" and imp.name}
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
                    EdgeCandidate("csharp-reference", owner, tok.text, tok.line, 0.7, f"ref {tok.text}"),
                )
        i += 1


def _skip_attributes(
    tokens: list[Token],
    index: int,
    end: int,
    owner: str,
    relative_path: str,
    result: ParseResult,
) -> int:
    while index < end and tokens[index].text == "[":
        attr_end = _skip_balanced(tokens, index, "[", "]")
        k = index + 1
        while k < attr_end - 1:
            if tokens[k].kind == "identifier":
                name, next_k = _read_dotted(tokens, k)
                short = name.rsplit(".", 1)[-1]
                if name in _TEST_ATTRIBUTES or short in _TEST_ATTRIBUTES:
                    _add_edge(
                        result,
                        EdgeCandidate("csharp-test-annotation", relative_path, name, tokens[k].line, 1.0, f"[{name}]"),
                    )
                k = next_k
                if k < attr_end - 1 and tokens[k].text == "(":
                    p_end = _skip_balanced(tokens, k, "(", ")")
                    _scan_body_references(tokens, k, p_end, owner, result)
                    k = p_end
                    continue
            k += 1
        index = attr_end
    return index


def _parse_block(
    tokens: list[Token],
    start: int,
    end: int,
    namespace: str | None,
    parent: str | None,
    parent_short: str | None,
    source: str,
    result: ParseResult,
    relative_path: str,
    depth: int,
) -> None:
    if depth > MAX_DEPTH:
        raise Unsupported("C# block nesting depth exceeded")
    i = start
    while i < end:
        i = _skip_attributes(tokens, i, end, parent or relative_path, relative_path, result)
        if i >= end:
            break
        if tokens[i].text == ";":
            i += 1
            continue

        # File-scoped or block-scoped namespace inside file
        if tokens[i].text == "namespace":
            ns_line = tokens[i].line
            i += 1
            ns_name, i = _read_dotted(tokens, i)
            if ns_name:
                _add_edge(
                    result,
                    EdgeCandidate("csharp-namespace", relative_path, ns_name, ns_line, 1.0, f"namespace {ns_name}"),
                )
            if i < end and tokens[i].text == ";":
                namespace = ns_name or namespace
                i += 1
                continue
            if i < end and tokens[i].text == "{":
                ns_end = _skip_balanced(tokens, i, "{", "}")
                _parse_block(tokens, i + 1, ns_end - 1, ns_name or namespace, parent, parent_short, source, result, relative_path, depth + 1)
                i = ns_end
                continue

        # Using directive (global using, using static, using Alias = ..., using Foo.Bar;)
        if tokens[i].text == "using" or (
            tokens[i].text == "global" and i + 1 < end and tokens[i + 1].text == "using"
        ):
            is_global = tokens[i].text == "global"
            u_line = tokens[i].line
            u_idx = i + (2 if is_global else 1)
            is_static = False
            if u_idx < end and tokens[u_idx].text == "static":
                is_static = True
                u_idx += 1
            first_name, u_idx = _read_dotted(tokens, u_idx)
            alias: str | None = None
            target = first_name
            if u_idx < end and tokens[u_idx].text == "=":
                alias = first_name
                u_idx += 1
                target, u_idx = _read_dotted(tokens, u_idx)
            elif is_static:
                alias = "static"
            if target:
                imported_name = target.rsplit(".", 1)[-1]
                result.imports.append(ImportRecord(target, imported_name, alias, u_line, is_relative=is_global))
                if is_global:
                    _add_edge(
                        result,
                        EdgeCandidate("csharp-global-using", relative_path, target, u_line, 0.9, f"global using {target}"),
                    )
            while u_idx < end and tokens[u_idx].text != ";":
                u_idx += 1
            i = u_idx + 1
            continue

        stmt_start = i
        # Scan modifiers for type or delegate declaration
        j = i
        kind = ""
        kw_idx = -1
        while j < end and tokens[j].text not in {"{", ";", "(", "=>", "="}:
            if tokens[j].text == "record":
                kind = "record"
                kw_idx = j
                if j + 1 < end and tokens[j + 1].text in {"class", "struct"}:
                    kw_idx = j + 1
                break
            if tokens[j].text in _TYPE_KEYWORDS or tokens[j].text == "delegate":
                kind = tokens[j].text
                kw_idx = j
                break
            j += 1

        if kw_idx != -1 and kind == "delegate":
            # delegate ReturnType Name(params);
            k = kw_idx + 1
            # find '('
            p_idx = k
            while p_idx < end and tokens[p_idx].text not in {"(", ";"}:
                p_idx += 1
            if p_idx > k and tokens[p_idx - 1].kind == "identifier":
                d_name = tokens[p_idx - 1].text
                d_qname = f"{parent}.{d_name}" if parent else d_name
                semi = p_idx
                while semi < end and tokens[semi].text != ";":
                    semi = _skip_balanced(tokens, semi, "(", ")") if tokens[semi].text == "(" else semi + 1
                _add_symbol(
                    result,
                    Symbol(
                        name=d_name,
                        qualified_name=d_qname,
                        kind="delegate",
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[min(semi, end - 1)].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[min(semi, end - 1)].line,
                        exported=True,
                        parent=parent,
                    ),
                )
                i = semi + 1
                continue

        if kw_idx != -1 and kw_idx + 1 < end and tokens[kw_idx + 1].kind == "identifier":
            name = tokens[kw_idx + 1].text
            qname = f"{parent}.{name}" if parent else name
            b = kw_idx + 2
            while b < end and tokens[b].text not in {"{", ";"}:
                b = _skip_balanced(tokens, b, "(", ")") if tokens[b].text == "(" else b + 1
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
                _parse_block(tokens, b + 1, body_end - 1, namespace, qname, name, source, result, relative_path, depth + 1)
                i = body_end
                continue
            if b < end and tokens[b].text == ";":
                # e.g., positional record Foo(int X);
                _add_symbol(
                    result,
                    Symbol(
                        name=name,
                        qualified_name=qname,
                        kind=kind,
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[b].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[b].line,
                        exported=True,
                        parent=parent,
                    ),
                )
                i = b + 1
                continue

        # Method, constructor, property, event, or field
        j = i
        paren_idx = -1
        while j < end and tokens[j].text not in {";", "{", "=>", "="}:
            if tokens[j].text == "(" and paren_idx == -1:
                paren_idx = j
                j = _skip_balanced(tokens, j, "(", ")")
                continue
            j += 1

        if paren_idx > stmt_start and tokens[paren_idx - 1].kind == "identifier":
            m_name = tokens[paren_idx - 1].text
            is_ctor = parent_short is not None and m_name == parent_short
            m_kind = "constructor" if is_ctor else "method"
            m_qname = f"{parent}.{m_name}" if parent else m_name
            after_paren = _skip_balanced(tokens, paren_idx, "(", ")")
            k = after_paren
            while k < end and tokens[k].text not in {"{", ";", "=>"}:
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
            if k < end and tokens[k].text in {";", "=>"}:
                semi = k
                if tokens[k].text == "=>":
                    while semi < end and tokens[semi].text != ";":
                        semi += 1
                _add_symbol(
                    result,
                    Symbol(
                        name=m_name,
                        qualified_name=m_qname,
                        kind=m_kind,
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[min(k, end - 1)].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[min(semi, end - 1)].line,
                        exported=True,
                        parent=parent,
                    ),
                )
                _scan_body_references(tokens, paren_idx, min(semi, end), m_qname, result)
                i = semi + 1
                continue

        # Property, event, or field
        is_event = any(tokens[t].text == "event" for t in range(stmt_start, min(j, end)))
        if j < end and tokens[j].text == "{" and j > stmt_start and tokens[j - 1].kind == "identifier":
            p_name = tokens[j - 1].text
            p_end = _skip_balanced(tokens, j, "{", "}")
            if parent and p_name not in KEYWORDS:
                pqname = f"{parent}.{p_name}"
                _add_symbol(
                    result,
                    Symbol(
                        name=p_name,
                        qualified_name=pqname,
                        kind="event" if is_event else "property",
                        signature=_bounded_header(source, tokens[stmt_start].offset, tokens[j].offset),
                        line_start=tokens[stmt_start].line,
                        line_end=tokens[p_end - 1].line,
                        exported=True,
                        parent=parent,
                    ),
                )
                _scan_body_references(tokens, stmt_start, p_end, pqname, result)
            i = p_end
            continue

        # Advance to ';' or '{'
        k = j
        while k < end and tokens[k].text not in {";", "{"}:
            k = _skip_balanced(tokens, k, "(", ")") if tokens[k].text == "(" else k + 1
        if k < end and tokens[k].text == ";":
            # Field, event field, or expression-bodied property
            name_tok_idx = j - 1 if j > stmt_start and tokens[j - 1].kind == "identifier" else k - 1
            if parent and name_tok_idx >= stmt_start and tokens[name_tok_idx].kind == "identifier":
                fname = tokens[name_tok_idx].text
                if fname not in KEYWORDS:
                    fqname = f"{parent}.{fname}"
                    fkind = "event" if is_event else ("property" if j < end and tokens[j].text == "=>" else "field")
                    _add_symbol(
                        result,
                        Symbol(
                            name=fname,
                            qualified_name=fqname,
                            kind=fkind,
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


def _parse_sln(relative_path: str, source: str) -> ParseResult:
    if len(source.encode("utf-8", errors="replace")) > MAX_SOURCE:
        return ParseResult(parse_error="Solution file exceeds source cap", summary=f"{CSHARP_REVISION}sln oversized")
    result = ParseResult()
    count = 0
    for match in _SLN_PROJECT_RE.finditer(source):
        proj_path = match.group("path").replace("\\", "/")
        if proj_path.lower().endswith((".csproj", ".fsproj", ".vbproj")):
            line = source.count("\n", 0, match.start()) + 1
            _add_edge(
                result,
                EdgeCandidate("csharp-sln-project", relative_path, proj_path, line, 0.9, f"sln project {proj_path}"),
            )
            count += 1
    result.summary = f"{CSHARP_REVISION}solution ({count} projects)"
    return result


def _parse_dotnet_xml(path: Path, relative_path: str, source: str) -> ParseResult:
    if len(source.encode("utf-8", errors="replace")) > MAX_SOURCE:
        return ParseResult(parse_error=".NET project XML exceeds source cap", summary=f"{CSHARP_REVISION}xml oversized")
    if _XML_UNSAFE_DECL_RE.search(source):
        return ParseResult(parse_error="Unsafe XML declaration rejected", summary=f"{CSHARP_REVISION}xml rejected")
    try:
        root = ET.fromstring(source)
    except ET.ParseError as exc:
        return ParseResult(parse_error=f"XMLParseError: {exc}", summary=f"{CSHARP_REVISION}malformed xml")

    for elem_count, _ in enumerate(root.iter(), start=1):
        if elem_count > MAX_XML_ELEMENTS:
            return ParseResult(parse_error=".NET project XML exceeds element cap", summary=f"{CSHARP_REVISION}xml oversized")

    result = ParseResult()
    if path.suffix.lower() == ".slnx":
        count = 0
        for elem in root.iter():
            if _strip_ns(elem.tag) == "Project":
                p = (elem.attrib.get("Path") or "").replace("\\", "/").strip()
                if p:
                    _add_edge(result, EdgeCandidate("csharp-sln-project", relative_path, p, 1, 0.9, f"slnx project {p}"))
                    count += 1
        result.summary = f"{CSHARP_REVISION}slnx ({count} projects)"
        return result

    proj_refs = 0
    for elem in root.iter():
        tag = _strip_ns(elem.tag)
        text = (elem.text or "").strip()
        if tag == "ProjectReference":
            inc = (elem.attrib.get("Include") or "").replace("\\", "/").strip()
            if inc:
                _add_edge(result, EdgeCandidate("csharp-project-ref", relative_path, inc, 1, 0.9, f"ProjectReference {inc}"))
                proj_refs += 1
        elif tag == "PackageReference":
            inc = (elem.attrib.get("Include") or "").strip()
            if inc:
                _add_edge(result, EdgeCandidate("csharp-package-ref", relative_path, inc, 1, 0.85, f"PackageReference {inc}"))
        elif tag == "IsTestProject" and text.lower() == "true":
            _add_edge(result, EdgeCandidate("csharp-test-project", relative_path, "true", 1, 1.0, "IsTestProject=true"))
        elif tag == "RootNamespace" and text:
            _add_edge(result, EdgeCandidate("csharp-root-namespace", relative_path, text, 1, 0.9, f"RootNamespace {text}"))
        elif tag == "ImplicitUsings" and text.lower() == "enable":
            _add_edge(result, EdgeCandidate("csharp-implicit-usings", relative_path, "enable", 1, 0.8, "ImplicitUsings=enable"))

    result.summary = f"{CSHARP_REVISION}.NET project ({proj_refs} ProjectReferences)"
    return result


class CSharpParser:
    languages = frozenset({"csharp"})

    def parse(self, path: Path, relative_path: str, source: str) -> ParseResult:
        if path.suffix.lower() == ".sln":
            return _parse_sln(relative_path, source)
        if is_dotnet_project_path(relative_path):
            return _parse_dotnet_xml(path, relative_path, source)
        result = ParseResult()
        try:
            tokens, has_conditional = _tokenize(source)
            if has_conditional:
                _add_edge(
                    result,
                    EdgeCandidate("csharp-limitation", relative_path, "conditional-compilation", 1, 0.5, "Conditional compilation (#if) present; branches not evaluated"),
                )
            _parse_block(tokens, 0, len(tokens), None, None, None, source, result, relative_path, 0)
            result.summary = f"{CSHARP_REVISION}{len(result.symbols)} symbols, {len(result.imports)} usings"
            return result
        except Unsupported as exc:
            return ParseResult(parse_error=str(exc), summary=f"{CSHARP_REVISION}unsupported ({exc})")
