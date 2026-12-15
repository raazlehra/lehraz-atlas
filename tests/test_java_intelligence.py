from __future__ import annotations

from pathlib import Path

from repomind.database import IndexDatabase
from repomind.indexer import Indexer
from repomind.java_analysis import JAVA_META_KEY, load_java_analysis
from repomind.parsers.java import JAVA_REVISION, MAX_SOURCE
from repomind.queries import callers, dependencies, impact, symbol_details
from repomind.retrieval import ContextRetriever
from repomind.scanner import classify_file
from repomind.test_impact import analyze_test_impact


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_java_core_declarations_imports_and_comments(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "pom.xml",
        """<project>
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.example</groupId>
  <artifactId>core</artifactId>
</project>
""",
    )
    _write(
        tmp_path,
        "src/main/java/com/example/Model.java",
        """package com.example;

// class FakeInComment {}
public record User(String name) {
    public static final String KIND = "class FakeInString {}";
    public enum Role { ADMIN, GUEST }
    public @interface Marker {}
}
""",
    )
    _write(
        tmp_path,
        "src/main/java/com/example/Service.java",
        """package com.example;

import com.example.User;
import static com.example.User.KIND;

public class Service {
    private final User owner;
    public Service(User owner) {
        this.owner = owner;
    }
    public String label() {
        return KIND;
    }
    public static class Helper {
        public void ping() {}
    }
}
""",
    )
    _write(
        tmp_path,
        "src/main/java/module-info.java",
        """module com.example.core {
    requires java.sql;
    exports com.example;
}
""",
    )

    result = Indexer(tmp_path).initialize()
    assert result.parse_errors == 0
    with IndexDatabase(tmp_path) as db:
        assert symbol_details(db, "User")["matches"]
        assert symbol_details(db, "User.Role")["matches"]
        assert symbol_details(db, "User.Marker")["matches"]
        assert symbol_details(db, "Service.Helper.ping")["matches"]
        assert symbol_details(db, "com.example.core")["matches"]
        assert not symbol_details(db, "FakeInComment")["matches"]
        assert not symbol_details(db, "FakeInString")["matches"]

        deps = dependencies(db, "src/main/java/com/example/Service.java")
        assert any(d["file"] == "src/main/java/com/example/Model.java" for d in deps["dependencies"])

        ctx = ContextRetriever(db).build_context("User Service label", budget=2000)
        assert any(c["path"] == "src/main/java/com/example/Service.java" for c in ctx["relevant_files"])

        imp = impact(db, "src/main/java/com/example/Model.java")
        assert any(
            item["file"] == "src/main/java/com/example/Service.java"
            for item in imp["direct_dependents"]
        )


def test_java_maven_multimodule_ambiguity_and_test_boundaries(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "pom.xml",
        """<project>
  <groupId>com.example</groupId>
  <artifactId>parent</artifactId>
  <modules>
    <module>api</module>
    <module>app</module>
    <module>dup-a</module>
    <module>dup-b</module>
  </modules>
</project>
""",
    )
    _write(
        tmp_path,
        "api/pom.xml",
        "<project><groupId>com.example</groupId><artifactId>api</artifactId></project>\n",
    )
    _write(
        tmp_path,
        "api/src/main/java/com/example/api/Clock.java",
        "package com.example.api;\npublic interface Clock { long now(); }\n",
    )
    _write(
        tmp_path,
        "app/pom.xml",
        """<project>
  <groupId>com.example</groupId>
  <artifactId>app</artifactId>
  <dependencies>
    <dependency><groupId>com.example</groupId><artifactId>api</artifactId></dependency>
    <dependency><groupId>com.example</groupId><artifactId>dup-a</artifactId></dependency>
    <dependency><groupId>com.example</groupId><artifactId>dup-b</artifactId></dependency>
  </dependencies>
</project>
""",
    )
    _write(
        tmp_path,
        "app/src/main/java/com/example/app/Runner.java",
        """package com.example.app;
import com.example.api.Clock;
public class Runner {
    public long run(Clock clock) { return clock.now(); }
}
""",
    )
    # Duplicate visible class in dup-a and dup-b should not be guessed by basename
    _write(
        tmp_path,
        "dup-a/pom.xml",
        "<project><groupId>com.example</groupId><artifactId>dup-a</artifactId></project>\n",
    )
    _write(
        tmp_path,
        "dup-a/src/main/java/com/example/dup/Dup.java",
        "package com.example.dup;\npublic class Dup {}\n",
    )
    _write(
        tmp_path,
        "dup-b/pom.xml",
        "<project><groupId>com.example</groupId><artifactId>dup-b</artifactId></project>\n",
    )
    _write(
        tmp_path,
        "dup-b/src/main/java/com/example/dup/Dup.java",
        "package com.example.dup;\npublic class Dup {}\n",
    )
    _write(
        tmp_path,
        "app/src/main/java/com/example/app/AmbiguousUser.java",
        "package com.example.app;\nimport com.example.dup.Dup;\npublic class AmbiguousUser {}\n",
    )

    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        runner_deps = dependencies(db, "app/src/main/java/com/example/app/Runner.java")
        assert any(
            d["file"] == "api/src/main/java/com/example/api/Clock.java"
            for d in runner_deps["dependencies"]
        )
        ambig_deps = dependencies(db, "app/src/main/java/com/example/app/AmbiguousUser.java")
        assert not any(
            d["file"] and "Dup.java" in str(d["file"])
            for d in ambig_deps["dependencies"]
        )
        analysis = load_java_analysis(db)
        assert any(
            "Ambiguous import" in note
            for note in analysis["files"]["app/src/main/java/com/example/app/AmbiguousUser.java"]["limitations"]
        )


def test_java_tests_annotations_and_test_impact(tmp_path: Path) -> None:
    _write(tmp_path, "mvnw", "#!/bin/sh\n")
    _write(
        tmp_path,
        "pom.xml",
        "<project><groupId>com.example</groupId><artifactId>demo</artifactId></project>\n",
    )
    _write(
        tmp_path,
        "src/main/java/com/example/Calc.java",
        "package com.example;\npublic class Calc { public int add(int a, int b) { return a + b; } }\n",
    )
    _write(
        tmp_path,
        "src/test/java/com/example/data/CalcSpec.java",
        """package com.example.data;
import com.example.Calc;
import org.junit.jupiter.api.Test;
public class CalcSpec {
    @Test
    void checksAdd() { new Calc().add(1, 2); }
}
""",
    )
    _write(
        tmp_path,
        "src/test/java/com/example/TestHelper.java",
        "package com.example;\npublic class TestHelper { public static int zero() { return 0; } }\n",
    )

    assert (
        classify_file(
            "src/test/java/com/example/data/CalcSpec.java",
            root=tmp_path,
        )[2]
        is True
    )

    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        report = analyze_test_impact(
            db,
            changed_files=["src/main/java/com/example/Calc.java"],
        )
        assert report["capabilities"]["by_language"]["java"]["dependency_graph_supported"] is True
        assert report["capabilities"]["by_language"]["java"]["runner_supported"] is True
        assert any(t["file"] == "src/test/java/com/example/data/CalcSpec.java" for t in report["existing_tests"])
        assert any(cmd["framework"] == "maven" and cmd["argv"][-1] == "test" for cmd in report["recommended_commands"])


def test_java_kotlin_mixed_interop(tmp_path: Path) -> None:
    _write(tmp_path, "settings.gradle.kts", 'include(":shared", ":web")\n')
    _write(tmp_path, "shared/build.gradle.kts", "")
    _write(tmp_path, "web/build.gradle.kts", 'dependencies { implementation(project(":shared")) }\n')
    _write(
        tmp_path,
        "shared/src/main/kotlin/com/example/shared/Token.kt",
        "package com.example.shared\nclass Token(val value: String)\n",
    )
    _write(
        tmp_path,
        "web/src/main/java/com/example/web/AuthFilter.java",
        """package com.example.web;
import com.example.shared.Token;
public class AuthFilter {
    public boolean accept(Token t) { return t != null; }
}
""",
    )

    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        deps = dependencies(db, "web/src/main/java/com/example/web/AuthFilter.java")
        assert any(
            d["type"] == "java-kotlin-interop"
            and d["file"] == "shared/src/main/kotlin/com/example/shared/Token.kt"
            for d in deps["dependencies"]
        )


def test_java_malformed_oversized_and_incremental_lifecycle(tmp_path: Path) -> None:
    _write(tmp_path, "pom.xml", "<!DOCTYPE foo><project></project>\n")
    _write(tmp_path, "src/main/java/Broken.java", "public class Broken { /* unterminated\n")
    _write(tmp_path, "src/main/java/Huge.java", "public class Huge {}\n" + (" " * (MAX_SOURCE + 10)))
    ok_file = _write(tmp_path, "src/main/java/Ok.java", "package demo;\npublic class Ok {}\n")

    idx = Indexer(tmp_path)
    first = idx.initialize()
    assert first.parse_errors == 3

    with IndexDatabase(tmp_path) as db:
        assert db.get_meta(JAVA_META_KEY) is not None
        row = db.all_files()["src/main/java/Ok.java"]
        assert str(row["summary"]).startswith(JAVA_REVISION)

    # Incremental modify, rename, delete
    ok_file.write_text("package demo;\npublic class Ok { public void run() {} }\n", encoding="utf-8")
    mod = idx.refresh()
    assert "src/main/java/Ok.java" in mod.changes.modified

    renamed = tmp_path / "src/main/java/OkRenamed.java"
    ok_file.rename(renamed)
    ren = idx.refresh()
    assert ("src/main/java/Ok.java", "src/main/java/OkRenamed.java") in ren.changes.renamed

    renamed.unlink()
    d = idx.refresh()
    assert "src/main/java/OkRenamed.java" in d.changes.deleted


def test_java_callers_where_statically_justified(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/main/java/com/example/Repo.java",
        "package com.example;\npublic class Repo {\n    public void save() {}\n}\n",
    )
    _write(
        tmp_path,
        "src/main/java/com/example/Controller.java",
        """package com.example;
public class Controller {
    public void handle(Repo repo) {
        repo.save();
    }
}
""",
    )
    Indexer(tmp_path).initialize()
    with IndexDatabase(tmp_path) as db:
        res = callers(db, "Repo")
        assert any(c["file"] == "src/main/java/com/example/Controller.java" for c in res["callers"])
