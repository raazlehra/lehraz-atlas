# b15-D: bounded Java, Maven, and Gradle repository intelligence

Atlas now extracts Java declarations, `module-info.java` directives, Maven `pom.xml`
metadata, and local static relationships through its existing parser, symbol/import/reference
tables, dependency graph, retriever, and test-impact planner. It executes no Java, Maven,
Gradle, or target command, resolves no remote dependency, and downloads no SDK.

## Capability matrix

| Area | Status | Evidence and boundary |
| --- | --- | --- |
| `.java`, packages and imports | Supported subset | Package/default package, explicit, wildcard, and static imports; comments, strings, and text blocks excluded from structure. |
| Declarations | Supported subset | Classes, interfaces, `@interface` annotations, records, enums, constructors, methods, fields, nested types, and `module-info.java` (`module`, `requires`, `exports`, `opens`). |
| Locations and hierarchy | Supported subset | Line spans and lexical parents (`parent.name`); headers bounded to 512 chars. |
| Local dependencies & callers | Supported subset | Single visible declaration file required; duplicate visible files stay ambiguous. Symbol-level callers emitted where statically justified. |
| Maven `pom.xml` | Supported literals | Safe XML parsing (rejects `DOCTYPE`/`ENTITY`, 10,000-element cap) for `<modules>`, `<parent>/<relativePath>`, and local `<dependencies>` matching indexed `groupId:artifactId`. |
| Gradle integration | Reused | Reuses existing `build.gradle`/`build.gradle.kts`/`settings.gradle(.kts)` literal module & project extraction. |
| Unit and instrumentation tests | Supported subset | `src/test/java`, `src/androidTest/java`, filename/layout evidence, JUnit 4, JUnit 5 (`@Test`, `@ParameterizedTest`, `@RepeatedTest`, `@TestFactory`, `@TestTemplate`), TestNG (`@Test`). |
| Test impact & commands | Partial | Static graph traversal only (not runtime coverage). Recommends `mvn`/`./mvnw`/`mvnw.cmd` `test` or `gradle`/`./gradlew` `test` without executing commands. |
| Mixed Java and Kotlin | Supported subset | Proven local Java-to-Kotlin symbol/import interop within visible modules; unresolved interop (`FileKt`, SAM/overload ambiguity) stays bounded. |
| Incremental updates | Supported | Content/classification changes, deletion, rename, and `Java v1.0 ` reader revision / `java.analysis.v1` fingerprint refresh. |

## Unsupported constructs and uncertainty

No Java compiler, type checker, overload resolution, reflection, annotation processor,
generated code, Maven/Gradle evaluator, or runtime coverage is claimed.

## Bounds

- Parser caps (`repomind/parsers/java.py`): 256,000 bytes, 40,000 tokens, nesting depth 128, 2,048 records per file, 10,000 XML elements per `pom.xml`.
- Topology caps (`repomind/java_analysis.py`): 5,000 files, 40,000 records per category, 20,000 edges, 64 resolution candidates, 2,000,000 bytes metadata.

## Real-repository qualification

- **Spring Petclinic** (`3be767b4d6ebde5e331302c546d31a3e6884737c`, 91 files):
  Recovered `OwnerController`, `Owner`, `OwnerRepository` symbols, `Owner.java` and `OwnerRepository.java` dependencies, and `OwnerControllerTests.java` test impact (`0` fresh reparsed files).
- **Apache Commons Lang** (`59ab5996de563d1dff4f5aaf41ae312b6852de23`):
  - Full repository (707 files, 98,200 references) exceeded the unchanged 40,000-record topology budget and correctly withheld graph promotion (`truncated: true`, `dependencies: 0`).
  - Bounded `commons-lang-time-case` (45 files, `src/main/java/.../time` + `src/test/java/.../time` + `pom.xml`) recovered `FastDateFormat`, `FastDateParser`, `FastDatePrinter` symbols, `FastDateParser.java` and `FastDatePrinter.java` dependencies, and `FastDateFormatTest.java` test impact (`0` parse errors, `0` fresh reparsed files).
