# b15-E: bounded C# and .NET repository intelligence

Atlas now extracts C# declarations, block/file-scoped namespaces, `using`/`global using`/alias/static
directives, `.sln`/`.slnx`/`.csproj`/`.props`/`.targets` project metadata, and local static
relationships through its existing parser, symbol/import/reference tables, dependency graph,
retriever, and test-impact planner. It executes no `dotnet`, MSBuild, Roslyn, or target command,
resolves no remote NuGet package, and downloads no SDK.

## Capability matrix

| Area | Status | Evidence and boundary |
| --- | --- | --- |
| `.cs`, namespaces and usings | Supported subset | Block-scoped and file-scoped namespaces; `using`, `global using`, `using static`, and `using Alias = ...`; comments, verbatim/raw strings, and `#if` directives excluded from structure. |
| Declarations | Supported subset | Classes, interfaces, structs, records (`record`, `record class`, `record struct`), enums, delegates, constructors, methods, properties, fields, events, partial and nested types. |
| Locations and hierarchy | Supported subset | Line spans and lexical parents (`parent.name`); headers bounded to 512 chars. |
| Local dependencies & callers | Supported subset | Single visible declaration file required (or same-project partial declaration); duplicate visible files stay ambiguous. Symbol-level callers emitted where statically justified. |
| `.NET` project metadata | Supported literals | Safe XML parsing (rejects `DOCTYPE`/`ENTITY`, 10,000-element cap) for `.csproj`, `.slnx`, `Directory.Build.props`, `Directory.Build.targets`, `Directory.Packages.props`, plus `.sln` project references and cycle detection. |
| Unit tests | Supported subset | xUnit (`[Fact]`, `[Theory]`), NUnit (`[Test]`, `[TestCase]`), MSTest (`[TestMethod]`, `[DataTestMethod]`), `<IsTestProject>true</IsTestProject>`, and standard test layouts. |
| Test impact & commands | Partial | Static graph traversal only (not runtime coverage). Recommends `dotnet test <sln_or_csproj>` without executing commands. |
| Incremental updates | Supported | Content/classification changes, deletion, rename, and `CSharp v1.0 ` reader revision / `csharp.analysis.v1` fingerprint refresh. |

## Unsupported constructs and uncertainty

No Roslyn compilation, full type/overload resolution, conditional compilation (`#if`) branch
evaluation, source-generated code, `dynamic` dispatch, reflection, MSBuild target/condition
evaluation, or runtime coverage is claimed.

## Bounds

- Parser caps (`repomind/parsers/csharp.py`): 256,000 bytes, 40,000 tokens, nesting depth 128, 2,048 records per file, 10,000 XML elements per project file.
- Topology caps (`repomind/csharp_analysis.py`): 5,000 files, 40,000 records per category, 20,000 edges, 64 resolution candidates, 2,000,000 bytes metadata.

## Real-repository qualification

- **Dapper** (`050288cf5c186af282848fbe760322c25de9a9ae`, 203 files):
  Recovered `CommandDefinition`, `CommandFlags`, `DbString` symbols, `Dapper/CommandFlags.cs` dependency, `Dapper.slnx` `dotnet test` recommendation, `0` parse errors, and `0` fresh reparsed files (`truncated: false`).
- **Humanizer** (`0f2420becbd59ea41c8f0d8725659f1da5a1260f`, 2,682 files):
  Full repository (84,444 references) exceeded the unchanged 40,000-record topology budget and correctly withheld C# graph promotion (`truncated: true`). Symbol search (`CasingExtensions`, `EnumDehumanizeExtensions`), context retrieval, and `Humanizer.slnx` `dotnet test` recommendation succeeded with `0` fresh reparsed files.
