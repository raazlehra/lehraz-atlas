import pytest

from repomind.database import IndexDatabase
from repomind.indexer import Indexer
from repomind.kotlin_analysis import load_kotlin_analysis
from repomind.queries import dependencies, impact
from repomind.scanner import classify_file
from tests.test_kotlin_intelligence import edges, parse, write
from tests.test_kotlin_intelligence import project as synthetic_project


@pytest.fixture
def project(tmp_path):
    return synthetic_project.__wrapped__(tmp_path)


@pytest.mark.parametrize(
    "annotation,imports",
    [
        ("Test", "import org.junit.Test"),
        ("Test", "import org.junit.jupiter.api.Test"),
        ("Check", "import kotlin.test.Test as Check"),
        ("org.junit.Test", ""),
        ("kotlin.test.Test", ""),
    ],
)
def test_import_bound_and_qualified_test_annotations(tmp_path, annotation, imports):
    write(
        tmp_path,
        "Unusual.kt",
        f"package checks\n{imports}\nclass Checks {{ @{annotation} fun verify() {{}} }}",
    )
    assert classify_file("Unusual.kt", root=tmp_path)[2]
    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        assert db.file_by_path("Unusual.kt")["is_test"]


def test_annotation_text_in_comments_strings_and_unbound_name_is_not_a_test(tmp_path):
    for source in (
        "// import org.junit.Test\n// @Test fun fake() {}",
        'val value="@org.junit.Test"',
        "class Checks { @Test fun verify() {} }",
    ):
        write(tmp_path, "Unusual.kt", source)
        assert not classify_file("Unusual.kt", root=tmp_path)[2]


def test_kotlin_symbol_dependency_navigation_is_explicitly_file_scoped(project):
    Indexer(project).initialize()
    with IndexDatabase(project) as db:
        report = dependencies(db, "sample.app.Screen")
        assert any(
            r["type"] == "kotlin-import" and r["file"].endswith("Store.kt")
            for r in report["dependencies"]
        )
        assert impact(db, "sample.core.Store")["tests_likely_affected"]


def test_wildcard_ambiguity_never_picks_first_match(project):
    write(project, "core/src/main/kotlin/OtherStore.kt", "package sample.alternative\nclass Store")
    write(
        project,
        "app/src/main/kotlin/Choice.kt",
        "package sample.app\nimport sample.core.*\nimport sample.alternative.*\nfun choose() = Store()",
    )
    Indexer(project).initialize()
    assert not any(s.endswith("Choice.kt") for s, _, _ in edges(project))


def test_import_alias_resolves_a_uniquely_named_top_level_extension(project):
    write(
        project,
        "core/src/main/kotlin/Extensions.kt",
        "package sample.core\nfun String.decorate() = this",
    )
    write(
        project,
        "app/src/main/kotlin/Use.kt",
        'package sample.app\nimport sample.core.decorate as prettify\nfun display() = "safe".prettify()',
    )
    Indexer(project).initialize()
    assert (
        "app/src/main/kotlin/Use.kt",
        "core/src/main/kotlin/Extensions.kt",
        "kotlin-import",
    ) in edges(project)


def test_qualified_resource_import_matches_only_own_module_namespace(project):
    write(
        project,
        "app/src/main/kotlin/Resource.kt",
        "package other.packagex\nimport sample.app.R\nfun screen() = R.layout.screen",
    )
    Indexer(project).initialize()
    assert (
        "app/src/main/kotlin/Resource.kt",
        "app/src/main/res/layout/screen.xml",
        "kotlin-resource",
    ) in edges(project)
    write(
        project,
        "app/src/main/kotlin/Resource.kt",
        "package other.packagex\nimport android.R\nfun screen() = R.layout.screen",
    )
    Indexer(project).refresh()
    assert not any(
        s.endswith("Resource.kt") and k == "kotlin-resource" for s, _, k in edges(project)
    )


def test_gradle_project_reference_requires_dependency_configuration(project):
    write(project, "app/build.gradle.kts", 'val unrelated = project(":core")')
    Indexer(project).initialize()
    assert not any(s.startswith("app/") and t.startswith("core/") for s, t, _ in edges(project))


def test_byte_bom_unicode_and_partial_construct_markers():
    result = parse(
        "\ufeffpackage sample\nclass Café\nexpect fun external()\ntypealias Alias = Café"
    )
    assert not result.parse_error
    assert any(s.name == "Café" for s in result.symbols)
    assert {"expect", "typealias"} <= {
        r.target for r in result.edges if r.kind == "kotlin-limitation"
    }


@pytest.mark.parametrize("limit", ["MAX_FILES", "MAX_RECORDS", "MAX_EDGES"])
def test_index_analysis_budgets_fail_conservatively(project, monkeypatch, limit):
    import repomind.kotlin_analysis as kotlin

    monkeypatch.setattr(kotlin, limit, 1)
    Indexer(project).initialize()
    with IndexDatabase(project) as db:
        assert load_kotlin_analysis(db)["truncated"]
        assert not db.connection.execute(
            "SELECT 1 FROM dependencies WHERE kind LIKE 'kotlin-%'"
        ).fetchone()


def test_existing_python_graph_is_not_made_ambiguous_by_kotlin_names(tmp_path):
    write(tmp_path, "target.py", "def work(): return 1\n")
    write(tmp_path, "caller.py", "from target import work\nwork()\n")
    Indexer(tmp_path).initialize()
    baseline = edges(tmp_path)
    assert ("caller.py", "target.py", "imports") in baseline
    write(tmp_path, "Target.kt", "package extra\nfun work() = 2\n")
    Indexer(tmp_path).refresh()
    assert edges(tmp_path) == baseline


def test_kotlin_unchanged_index_missing_revision_reparses_without_schema_change(project):
    Indexer(project).initialize()
    with IndexDatabase(project) as db:
        db.connection.execute(
            "UPDATE files SET summary='fallback structural scan' WHERE language='kotlin'"
        )
        db.connection.commit()
    assert Indexer(project).refresh().parsed_files > 0
    with IndexDatabase(project) as db:
        assert db.get_meta("schema_version") == "2"
    assert Indexer(project).refresh().parsed_files == 0


def test_gradle_test_package_named_data_is_not_confused_with_support(tmp_path):
    path = "app/src/test/kotlin/sample/data/RepositoryTest.kt"
    write(
        tmp_path,
        path,
        "package sample.data\nimport org.junit.Test\nclass RepositoryTest { @Test fun check() {} }",
    )
    assert classify_file(path, root=tmp_path)[2]
    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        assert db.file_by_path(path)["is_test"]
        db.connection.execute("UPDATE files SET is_test=0,purpose='source' WHERE path=?", (path,))
        db.connection.commit()
    assert Indexer(tmp_path).refresh().parsed_files == 1


def test_kotlin_test_support_without_annotations_remains_support(tmp_path):
    path = "app/src/test/kotlin/sample/fixtures/Helper.kt"
    write(tmp_path, path, "package sample.fixtures\nclass Helper")
    assert not classify_file(path, root=tmp_path)[2]


def test_template_expressions_are_skipped_without_promoting_embedded_declarations():
    source = 'package sample\nval text = "${if (ok) "class Fake {}" else "fun nope() {}"}"\nfun real() {}'
    result = parse(source)
    assert result.parse_error is None
    assert {s.name for s in result.symbols} == {"text", "real"}
    assert any(r.target == "template-expressions" for r in result.edges)


def test_gradle_unit_recommendation_never_claims_instrumentation_coverage(project):
    from repomind.test_impact import analyze_test_impact

    Indexer(project).initialize()
    with IndexDatabase(project) as db:
        report = analyze_test_impact(db, ["core/src/main/kotlin/service/Store.kt"])
    for command in report["recommended_commands"]:
        if command["framework"] == "gradle":
            assert not any("/androidTest/" in p for p in command["related_tests"])


def test_literal_groovy_settings_and_unsupported_slashy_strings():
    result = parse("include ':app', ':core'", "settings.gradle")
    assert {r.target for r in result.edges if r.kind == "kotlin-include"} == {":app", ":core"}
    result = parse('def text = /include(":core")/', "settings.gradle")
    assert not any(r.kind == "kotlin-include" for r in result.edges)
    assert any(r.target == "groovy-slashy-syntax" for r in result.edges)


def test_lambda_local_function_is_not_promoted_as_package_export(tmp_path):
    write(tmp_path, "Local.kt", "package sample\nval block = run { fun hidden() = 1\nhidden() }")
    write(tmp_path, "Use.kt", "package other\nimport sample.hidden\nfun external() = hidden()")
    Indexer(tmp_path).initialize()
    assert not any(s == "Use.kt" for s, _, _ in edges(tmp_path))
    with IndexDatabase(tmp_path) as db:
        row = db.connection.execute(
            "SELECT exported,qualified_name FROM symbols WHERE name='hidden'"
        ).fetchone()
        assert row is not None and not row["exported"] and "<local@" in row["qualified_name"]


@pytest.mark.parametrize("atlas", [False, True])
def test_both_cli_identities_expose_kotlin_symbols(tmp_path, capsys, atlas):
    import json

    from repomind.cli import atlas_main, main

    write(tmp_path, "Feature.kt", "package fixture\nfun kotlinAnswer(): Int = 42")
    Indexer(tmp_path).initialize()
    entrypoint = atlas_main if atlas else main
    assert entrypoint(["symbol", "kotlinAnswer", "-C", str(tmp_path), "--format", "json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["matches"][0]["name"] == "fixture.kotlinAnswer"
    assert result["matches"][0]["kind"] == "function"


@pytest.mark.anyio
@pytest.mark.parametrize("atlas", [False, True])
async def test_both_mcp_namespaces_expose_kotlin_symbols(tmp_path, atlas):
    from mcp import Client

    from repomind.mcp import create_server

    write(tmp_path, "Feature.kt", "package fixture\nfun kotlinAnswer(): Int = 42")
    Indexer(tmp_path).initialize()
    async with Client(create_server(atlas=atlas)) as client:
        result = await client.call_tool(
            "atlas_symbol" if atlas else "repomind_symbol",
            {"repository": str(tmp_path), "symbol": "kotlinAnswer"},
        )
    assert not result.is_error
    assert result.structured_content["matches"][0]["name"] == "fixture.kotlinAnswer"


def test_resource_parameter_shadow_is_not_android_resource_evidence(project):
    write(
        project,
        "app/src/main/kotlin/Shadow.kt",
        "package sample.app\nfun draw(R: Any) = R.layout.screen",
    )
    Indexer(project).initialize()
    assert not any(s.endswith("Shadow.kt") and k == "kotlin-resource" for s, _, k in edges(project))
