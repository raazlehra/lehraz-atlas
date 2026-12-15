# Lehraz Atlas Free v2.0.0b15 (Release Candidate)

**Status:** Release candidate (not yet published to GitHub Releases or PyPI).

## Highlights

- **Kotlin & Android (`b15-C`):** Bounded `.kt`/`.kts` declarations, packages, imports, aliases, local module visibility, unit/instrumentation test classification (`src/test/kotlin`, `src/androidTest/kotlin`), Gradle `settings.gradle(.kts)`/`build.gradle(.kts)` literal references, and own-module `R.type.name` XML resource navigation.
- **Java, Maven & Gradle (`b15-D`):** Bounded `.java` declarations (classes, interfaces, `@interface`, records, enums, constructors, methods, fields, nested types), `module-info.java`, explicit/wildcard/static imports, `pom.xml` modules/parent/local dependencies, Gradle reuse, JUnit 4/5 & TestNG classification, `mvn`/`gradle` unit-test command recommendations (never executed), and proven Java-to-Kotlin local interop.
- **C# & .NET (`b15-E`):** Bounded `.cs` declarations (block/file-scoped namespaces, `using`/`global using`/alias/static, classes, interfaces, structs, records, enums, delegates, constructors, methods, properties, fields, events, partial/nested types), `.sln`/`.slnx`/`.csproj`/`.props`/`.targets` project metadata, cycle detection, xUnit/NUnit/MSTest classification, and `dotnet test` command recommendations (never executed).
- **Packaged Worker Preflight & Discovery (`b15-A`, `b15-B`, `b15-F`):** Packaged `repomind.worker_preflight` and `repomind.worker_discovery` inside the `repomind` distribution with backward-compatible `APPROVED_ATLAS_VERSIONS = {"2.0.0b14", "2.0.0b15"}` while preserving strict executable SHA-256 and containment checks.

## Compatibility

- CLI identities preserved: `lehraz-atlas`, `repomind`, and `python -m repomind`.
- MCP namespaces preserved: `12` `atlas_*` tools and `12` `repomind_*` tools.
- Database schema version `2` preserved; existing `.repomind` indexes and manual memory remain compatible and upgrade incrementally via reader revisions (`Kotlin v1.3 `, `Java v1.0 `, `CSharp v1.0 `).
- Upgrade from `v2.0.0b14` and rollback to `v2.0.0b14` remain non-destructive.

## Known Limitations

- **Bounded static analysis only:** No compiler/type-checker semantics, overload resolution, runtime call graphs, reflection, source generators, build-script evaluation, or runtime test coverage are claimed.
- **Large-repository topology limits:** Repositories exceeding the unchanged 40,000-record topology budget (e.g. full `kotlinx.coroutines`, full `commons-lang`, full `Humanizer`) withhold graph promotion and mark `truncated: true`; bounded subsets qualify cleanly.
- **C# extension-method attribution:** Extension-method calls on receiver values without explicit static class references (e.g. `Dapper` / `Humanizer` extension methods) do not link to tests without Roslyn type inference.
- **Static test relevance:** Recommended `mvn`, `gradle`, and `dotnet test` commands are data-only and never executed.
- **Local Windows qualification:** Hosted Windows/Linux CI covers the full matrix; local Windows runs may skip or hit `MAX_PATH` on deeply nested parametrized `go_intelligence` temp paths.
- **No provider quota savings claimed:** No provider token or quota savings are claimed.
