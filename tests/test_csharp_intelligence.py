from __future__ import annotations

from pathlib import Path

from repomind.csharp_analysis import CSHARP_META_KEY, load_csharp_analysis
from repomind.database import IndexDatabase
from repomind.indexer import Indexer
from repomind.parsers.csharp import CSHARP_REVISION, MAX_SOURCE
from repomind.queries import callers, dependencies, impact, symbol_details
from repomind.retrieval import ContextRetriever
from repomind.test_impact import analyze_test_impact


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_csharp_core_declarations_namespaces_usings_and_partial(tmp_path: Path) -> None:
    _write(tmp_path, "App.sln", 'Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Core", "src\\Core\\Core.csproj", "{11111111-1111-1111-1111-111111111111}"\n')
    _write(tmp_path, "src/Core/Core.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>\n")
    _write(tmp_path, "src/Core/GlobalUsings.cs", "global using Core.Domain;\n")
    _write(
        tmp_path,
        "src/Core/Domain/User.cs",
        """namespace Core.Domain;

// class FakeComment {}
public record User(string Name)
{
    public string Raw => \"\"\"class FakeString {}\"\"\";
    public event Action? Changed;
    public enum Role { Admin, Guest }
}
public delegate void AuditHandler(string message);
""",
    )
    _write(
        tmp_path,
        "src/Core/Service/UserService.Part1.cs",
        """namespace Core.Service
{
    using U = Core.Domain.User;
    public partial class UserService
    {
        public string Label(U user) => user.Name;
    }
}
""",
    )
    _write(
        tmp_path,
        "src/Core/Service/UserService.Part2.cs",
        """namespace Core.Service;
public partial class UserService
{
    public int Version { get; set; }
    public struct Meta { public int Code; }
}
""",
    )

    result = Indexer(tmp_path).initialize()
    assert result.parse_errors == 0
    with IndexDatabase(tmp_path) as db:
        assert symbol_details(db, "User")["matches"]
        assert symbol_details(db, "User.Role")["matches"]
        assert symbol_details(db, "AuditHandler")["matches"]
        assert symbol_details(db, "UserService.Label")["matches"]
        assert symbol_details(db, "UserService.Version")["matches"]
        assert symbol_details(db, "UserService.Meta")["matches"]
        assert not symbol_details(db, "FakeComment")["matches"]
        assert not symbol_details(db, "FakeString")["matches"]

        deps = dependencies(db, "src/Core/Service/UserService.Part1.cs")
        assert any(d["file"] == "src/Core/Domain/User.cs" for d in deps["dependencies"])

        ctx = ContextRetriever(db).build_context("UserService Label", budget=2000)
        assert any(c["path"] == "src/Core/Service/UserService.Part1.cs" for c in ctx["relevant_files"])

        imp = impact(db, "src/Core/Domain/User.cs")
        assert any(
            item["file"] == "src/Core/Service/UserService.Part1.cs"
            for item in imp["direct_dependents"]
        )

        res = callers(db, "User")
        assert any(c["file"] == "src/Core/Service/UserService.Part1.cs" for c in res["callers"])


def test_csharp_project_refs_cycles_ambiguity_and_tests(tmp_path: Path) -> None:
    _write(tmp_path, "App.slnx", '<Solution><Project Path="src/Lib/Lib.csproj" /><Project Path="tests/Lib.Tests/Lib.Tests.csproj" /></Solution>\n')
    _write(tmp_path, "Directory.Build.props", "<Project><PropertyGroup><Nullable>enable</Nullable></PropertyGroup></Project>\n")
    _write(
        tmp_path,
        "src/Lib/Lib.csproj",
        """<Project Sdk="Microsoft.NET.Sdk">
  <ItemGroup><ProjectReference Include="..\\CycleB\\CycleB.csproj" /></ItemGroup>
</Project>
""",
    )
    _write(
        tmp_path,
        "src/CycleB/CycleB.csproj",
        """<Project Sdk="Microsoft.NET.Sdk">
  <ItemGroup><ProjectReference Include="..\\Lib\\Lib.csproj" /></ItemGroup>
</Project>
""",
    )
    _write(
        tmp_path,
        "src/Lib/Calculator.cs",
        """namespace Lib;
#if DEBUG
public class DebugOnly {}
#endif
public class Calculator { public int Add(int a, int b) => a + b; }
""",
    )
    _write(
        tmp_path,
        "tests/Lib.Tests/Lib.Tests.csproj",
        """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><IsTestProject>true</IsTestProject></PropertyGroup>
  <ItemGroup>
    <PackageReference Include="xunit" Version="2.9.0" />
    <ProjectReference Include="..\\..\\src\\Lib\\Lib.csproj" />
  </ItemGroup>
</Project>
""",
    )
    _write(
        tmp_path,
        "tests/Lib.Tests/CalculatorFacts.cs",
        """namespace Lib.Tests;
using Lib;
using Xunit;
public class CalculatorFacts
{
    [Fact]
    public void AddsNumbers() { var c = new Calculator(); }
}
""",
    )

    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        analysis = load_csharp_analysis(db)
        assert any("cycle" in note.lower() for note in analysis["notes"])
        assert any("conditional" in note.lower() for note in analysis["files"]["src/Lib/Calculator.cs"]["limitations"])

        report = analyze_test_impact(db, changed_files=["src/Lib/Calculator.cs"])
        assert report["capabilities"]["by_language"]["csharp"]["dependency_graph_supported"] is True
        assert report["capabilities"]["by_language"]["csharp"]["runner_supported"] is True
        assert any(t["file"] == "tests/Lib.Tests/CalculatorFacts.cs" for t in report["existing_tests"])
        assert any(cmd["framework"] == "dotnet" and cmd["argv"][:2] == ["dotnet", "test"] for cmd in report["recommended_commands"])


def test_csharp_malformed_oversized_and_incremental_lifecycle(tmp_path: Path) -> None:
    _write(tmp_path, "Bad.csproj", "<!DOCTYPE foo><Project></Project>\n")
    _write(tmp_path, "Broken.cs", "public class Broken { /* unterminated\n")
    _write(tmp_path, "Huge.cs", "public class Huge {}\n" + (" " * (MAX_SOURCE + 10)))
    ok = _write(tmp_path, "Ok.cs", "namespace Demo;\npublic class Ok {}\n")

    idx = Indexer(tmp_path)
    first = idx.initialize()
    assert first.parse_errors == 3

    with IndexDatabase(tmp_path) as db:
        assert db.get_meta(CSHARP_META_KEY) is not None
        assert str(db.all_files()["Ok.cs"]["summary"]).startswith(CSHARP_REVISION)

    ok.write_text("namespace Demo;\npublic class Ok { public void Run() {} }\n", encoding="utf-8")
    assert "Ok.cs" in idx.refresh().changes.modified

    renamed = tmp_path / "OkRenamed.cs"
    ok.rename(renamed)
    assert ("Ok.cs", "OkRenamed.cs") in idx.refresh().changes.renamed

    renamed.unlink()
    assert "OkRenamed.cs" in idx.refresh().changes.deleted
