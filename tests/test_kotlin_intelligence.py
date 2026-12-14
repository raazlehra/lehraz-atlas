from __future__ import annotations

import json
from pathlib import Path

import pytest

from repomind import services
from repomind.config import Config
from repomind.database import IndexDatabase
from repomind.indexer import Indexer
from repomind.kotlin_analysis import KOTLIN_META_KEY, load_kotlin_analysis
from repomind.parsers import ParserRegistry
from repomind.parsers.kotlin import KotlinParser
from repomind.queries import dependencies, impact, symbol_details
from repomind.scanner import RepositoryScanner, classify_file
from repomind.test_impact import TestImpactLimits as Limits
from repomind.test_impact import analyze_test_impact


def write(root: Path, name: str, source: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def parse(source: str, name: str = "Unit.kt"):
    return KotlinParser().parse(Path(name), name, source)


def edges(root: Path):
    with IndexDatabase(root) as db:
        return {
            (str(r[0]), str(r[1]), str(r[2]))
            for r in db.connection.execute(
                "SELECT s.path,t.path,d.kind FROM dependencies d JOIN files s ON s.id=d.source_file_id JOIN files t ON t.id=d.target_file_id"
            )
        }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    write(tmp_path, "settings.gradle.kts", 'include(":app", ":core", ":other")\n')
    write(
        tmp_path,
        "app/build.gradle.kts",
        'android { namespace = "sample.app" }\ndependencies { implementation(project(":core")) }\n',
    )
    write(tmp_path, "core/build.gradle.kts", 'plugins { kotlin("jvm") }\n')
    write(tmp_path, "other/build.gradle.kts", 'plugins { kotlin("jvm") }\n')
    write(
        tmp_path,
        "core/src/main/kotlin/service/Model.kt",
        "package sample.core\ndata class Model(val value: String)\n",
    )
    write(tmp_path, "other/src/main/kotlin/service/Model.kt", "package sample.core\nclass Model\n")
    write(
        tmp_path,
        "core/src/main/kotlin/service/Store.kt",
        'package sample.core\nclass Store { fun load(): Model = Model("safe") }\n',
    )
    write(
        tmp_path,
        "app/src/main/kotlin/ui/Screen.kt",
        "package sample.app\nimport sample.core.Store as Repository\nimport sample.core.Model\nclass Screen { val store = Repository()\nfun render() = R.layout.screen }\n",
    )
    write(tmp_path, "app/src/main/res/layout/screen.xml", "<LinearLayout/>")
    write(
        tmp_path,
        "app/src/test/kotlin/ui/ScreenTest.kt",
        "package sample.app\nimport kotlin.test.Test\nimport sample.core.Store\nclass ScreenTest { @Test fun check() { Store().load() } }\n",
    )
    write(
        tmp_path,
        "app/src/androidTest/kotlin/ui/ScreenDevice.kt",
        "package sample.app\nimport org.junit.Test\nimport sample.core.Store\nclass ScreenDevice { @Test fun exercise() { Store() } }\n",
    )
    write(tmp_path, "app/src/main/java/Legacy.java", "package sample.app; class Legacy {}")
    return tmp_path


def test_declarations_aliases_nested_locations_and_extensions():
    source = """package sample
import sample.core.Model as Item
// class Fake { fun injected() {} }
val text = "class Ghost { fun phantom() {} }"
data class Entry(val id: Int) {
  class Nested { fun work() = 1 }
  companion object { val count = 1 }
}
sealed class State
interface Reader { fun read(): String }
object Singleton { fun execute() {} }
fun String.decorate(prefix: String): String = prefix + this
"""
    result = parse(source)
    assert result.parse_error is None
    symbols = {s.qualified_name: s for s in result.symbols}
    assert "sample.Entry.Nested.work" in symbols
    assert "sample.Entry.id" in symbols
    assert symbols["sample.Entry"].line_start == 5 and symbols["sample.Entry"].line_end == 8
    assert symbols["sample.decorate"].kind == "extension-function"
    assert symbols["sample.Singleton"].kind == "object"
    assert symbols["sample.State"].kind == "class"
    assert "data class" in symbols["sample.Entry"].signature
    assert "sealed class" in symbols["sample.State"].signature
    assert result.imports[0].alias == "Item"
    assert not {"Fake", "injected", "Ghost", "phantom"} & {s.name for s in result.symbols}


def test_nested_comments_raw_strings_and_character_literals_do_not_create_structure():
    result = parse(
        'package x\n/* outer /* class Fake {} */ fun nope() {} */\nval value="""class AlsoFake { fun absent() {} }"""\nval brace=\'}\'\nfun real() {}\n'
    )
    assert result.parse_error is None
    assert {s.name for s in result.symbols} == {"value", "brace", "real"}


@pytest.mark.parametrize(
    "source",
    [
        "package x\nclass Broken {",
        "package x\n/* unterminated",
        'package x\nval x="bad',
        "package x\nfun bad(] {}",
        "package x\nimport x.Y as\n",
    ],
)
def test_malformed_files_promote_no_graph_evidence(source):
    result = parse(source)
    assert result.parse_error and not result.symbols and not result.imports and not result.edges


def test_source_token_and_depth_budgets(monkeypatch):
    import repomind.parsers.kotlin as kotlin

    assert parse("x" * 256001).parse_error
    monkeypatch.setattr(kotlin, "MAX_TOKENS", 10)
    assert parse(" ".join("name" for _ in range(11))).parse_error
    monkeypatch.setattr(kotlin, "MAX_TOKENS", 40000)
    assert parse("(" * 129 + ")" * 129).parse_error


def test_general_scripts_file_only_and_gradle_literals_skip_comments_strings():
    script = parse('println("not executed")', "sample.kts")
    assert not script.symbols and any(r.target == "script" for r in script.edges)
    gradle = parse(
        '/* include(":evil") */\nval text="include(\\":fake\\")"\ninclude(":app", ":core")',
        "settings.gradle.kts",
    )
    assert {r.target for r in gradle.edges if r.kind == "kotlin-include"} == {":app", ":core"}
    assert any(
        r.target == "dynamic-settings"
        for r in parse("include(moduleName)", "settings.gradle.kts").edges
    )
    assert any(
        r.target == "project-mapping"
        for r in parse('project(":x").projectDir = file("../x")', "settings.gradle.kts").edges
    )


def test_registry_and_scanner_preserve_source_and_build_config_purposes(project):
    files = {r.path: r for r in RepositoryScanner(project, Config()).scan()}
    assert files["app/build.gradle.kts"].purpose == "configuration"
    assert files["app/src/main/kotlin/ui/Screen.kt"].language == "kotlin"
    assert files["app/src/androidTest/kotlin/ui/ScreenDevice.kt"].is_test
    result = ParserRegistry().parse(
        project / "app/build.gradle.kts", "app/build.gradle.kts", "config"
    )
    assert any(r.kind == "kotlin-project" for r in result.edges)
    assert classify_file("core/src/test/kotlin/Checks.kt")[2]


def test_module_visibility_aliases_resources_context_and_test_impact(project):
    Indexer(project).initialize()
    graph = edges(project)
    screen = "app/src/main/kotlin/ui/Screen.kt"
    store = "core/src/main/kotlin/service/Store.kt"
    model = "core/src/main/kotlin/service/Model.kt"
    assert (screen, store, "kotlin-import") in graph
    assert (screen, model, "kotlin-import") in graph
    assert not any(t.startswith("other/") and s == screen for s, t, _ in graph)
    assert (screen, "app/src/main/res/layout/screen.xml", "kotlin-resource") in graph
    assert ("app/build.gradle.kts", "core/build.gradle.kts", "kotlin-gradle-project") in graph
    with IndexDatabase(project) as db:
        assert symbol_details(db, "sample.core.Store")["matches"]
        assert dependencies(db, screen)["dependencies"]
        assert impact(db, store)["tests_likely_affected"]
        result = analyze_test_impact(db, [store])
        tests = {r["file"] for r in result["existing_tests"]}
        assert {
            "app/src/test/kotlin/ui/ScreenTest.kt",
            "app/src/androidTest/kotlin/ui/ScreenDevice.kt",
        } <= tests
        assert result["capabilities"]["by_language"]["kotlin"]["test_selection_supported"]
        assert not result["capabilities"]["by_language"]["kotlin"]["runner_supported"]
        assert result["capabilities"]["by_language"]["kotlin"]["dependency_graph_supported"]
        assert load_kotlin_analysis(db)["files"][screen]["module"] == "app"
    context = services.context(project, "Trace Screen Repository Store", level=1, budget=2000)
    assert any(r["path"] == screen for r in context["context"]["relevant_files"])


def test_same_package_unique_reference_is_proven_without_import(project):
    Indexer(project).initialize()
    assert (
        "core/src/main/kotlin/service/Store.kt",
        "core/src/main/kotlin/service/Model.kt",
        "kotlin-reference",
    ) in edges(project)


def test_ambiguous_visible_imports_never_pick_arbitrary_module(project):
    write(
        project,
        "app/build.gradle.kts",
        'dependencies { implementation(project(":core"))\nimplementation(project(":other")) }',
    )
    Indexer(project).initialize()
    assert not any(s.endswith("Screen.kt") and t.endswith("Model.kt") for s, t, _ in edges(project))
    with IndexDatabase(project) as db:
        notes = load_kotlin_analysis(db)["files"]["app/src/main/kotlin/ui/Screen.kt"]["limitations"]
        assert any("Ambiguous" in n for n in notes)


def test_duplicate_alias_and_wildcard_ambiguity_are_not_promoted(project):
    write(
        project,
        "app/src/main/kotlin/Ambiguous.kt",
        "package sample.app\nimport sample.core.Store as Chosen\nimport sample.core.Model as Chosen\nfun f() = Chosen()\n",
    )
    Indexer(project).initialize()
    assert not any(s.endswith("Ambiguous.kt") for s, _, _ in edges(project))


def test_java_mixed_boundary_remains_unresolved(project):
    write(
        project,
        "app/src/main/kotlin/Bridge.kt",
        "package sample.app\nimport sample.app.Legacy\nclass Bridge { val old=Legacy() }",
    )
    Indexer(project).initialize()
    assert not any(s.endswith("Bridge.kt") and t.endswith(".java") for s, t, _ in edges(project))
    with IndexDatabase(project) as db:
        assert any(
            "mixed-source" in n
            for n in load_kotlin_analysis(db)["files"]["app/src/main/kotlin/Bridge.kt"][
                "limitations"
            ]
        )


def test_incremental_refresh_deletion_rename_and_old_index_upgrade(project):
    Indexer(project).initialize()
    assert Indexer(project).refresh().parsed_files == 0
    source = project / "core/src/main/kotlin/service/Store.kt"
    source.write_text(source.read_text().replace("fun load", "fun fetch"))
    assert Indexer(project).refresh().parsed_files == 1
    renamed = source.with_name("Storage.kt")
    source.rename(renamed)
    result = Indexer(project).refresh()
    assert result.changes.renamed and result.parsed_files == 1
    assert not any(t.endswith("/Store.kt") for _, t, _ in edges(project))
    renamed.unlink()
    Indexer(project).refresh()
    assert not any(t.endswith("/Storage.kt") for _, t, _ in edges(project))
    with IndexDatabase(project) as db:
        db.connection.execute("DELETE FROM meta WHERE key=?", (KOTLIN_META_KEY,))
        db.connection.commit()
    assert Indexer(project).refresh().parsed_files > 0
    assert Indexer(project).refresh().parsed_files == 0


def test_topology_and_output_budgets_report_partial(project, monkeypatch):
    import repomind.kotlin_analysis as kotlin

    monkeypatch.setattr(kotlin, "MAX_EDGES", 1)
    Indexer(project).initialize()
    with IndexDatabase(project) as db:
        assert load_kotlin_analysis(db)["truncated"]
        assert not db.connection.execute(
            "SELECT 1 FROM dependencies WHERE kind LIKE 'kotlin-%'"
        ).fetchone()
        report = analyze_test_impact(
            db, ["app/src/main/kotlin/ui/Screen.kt"], limits=Limits(max_output_bytes=6000)
        )
        assert len(json.dumps(report, separators=(",", ":")).encode()) <= 6000
        assert report["analysis_status"] == "truncated"


def test_resource_reference_requires_own_namespace_and_no_shadow_class(project):
    write(
        project,
        "app/src/main/kotlin/R.kt",
        "package sample.app\nclass R { object layout { val screen=1 } }",
    )
    Indexer(project).initialize()
    assert not any(k == "kotlin-resource" for _, _, k in edges(project))


def test_test_only_project_dependency_does_not_leak_into_main(project):
    write(project, "app/build.gradle.kts", 'dependencies { testImplementation(project(":core")) }')
    Indexer(project).initialize()
    graph = edges(project)
    assert not any(s.endswith("Screen.kt") and t.startswith("core/") for s, t, _ in graph)
    assert any(s.endswith("ScreenTest.kt") and t.startswith("core/") for s, t, _ in graph)


def test_gradle_outside_paths_and_dynamic_project_mapping_do_not_resolve(project):
    write(
        project,
        "settings.gradle.kts",
        'include(":app", ":core")\nproject(":core").projectDir=file("../../outside")',
    )
    Indexer(project).initialize()
    assert not any(s.startswith("app/") and t.startswith("core/") for s, t, _ in edges(project))


def test_containment_ignores_symlinked_kotlin_source(tmp_path):
    outside = write(tmp_path, "outside/Secret.kt", "package leak\nclass Secret")
    root = tmp_path / "repo"
    root.mkdir()
    try:
        (root / "linked.kt").symlink_to(outside)
    except OSError:
        pytest.skip("Platform does not permit symlink creation")
    assert not list(RepositoryScanner(root, Config()).scan())
