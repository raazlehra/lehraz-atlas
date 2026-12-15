# b15-C: bounded Kotlin and Android repository intelligence

Atlas now extracts Kotlin declarations and local static relationships through its
existing parser, symbol/import/reference tables, dependency graph, retriever and
test-impact planner. It executes no Kotlin, Gradle script or target command, resolves
no remote dependency and downloads no SDK. Both CLI identities and MCP namespaces,
database schema version 2 and published b14 artifacts remain unchanged.

## Capability matrix

| Area | Status | Evidence and boundary |
| --- | --- | --- |
| `.kt`, packages and imports | Supported subset | Package/default package, explicit and wildcard imports, aliases; comments and strings are excluded from structure. |
| Declarations | Supported subset | Classes, interfaces, named/companion objects, data/sealed modifiers in signatures, functions, simple extension functions, properties and top-level declarations. |
| Locations and hierarchy | Supported subset | Line spans and lexical parents for named bodies; anonymous scopes are marked local and cannot become package exports. Header display is bounded to 512 characters. |
| Local dependencies | Supported subset | A single visible declaration file must be proven. Overloads in the same file produce file-level evidence; duplicate visible files remain ambiguous. No global basename guessing. |
| Local package references | Partial | Unique same-package or import-bound lexical references. This is neither a type checker nor receiver/call-target inference. |
| Context/dependencies/impact | Supported subset | Existing file graph and ranking; Kotlin symbol dependency navigation is explicitly file scoped. No runtime call graph is claimed. |
| Unit and instrumentation tests | Supported subset | `src/test/kotlin`, `src/androidTest/kotlin`, Kotlin in Gradle `java` roots, filename/layout evidence, explicit/aliased/qualified JUnit and kotlin.test `Test` annotations. |
| Test impact | Partial | Existing bounded graph traversal supplies potentially relevant tests, not coverage. Kotlin bypasses generic filename-only attribution. `runner_supported` is false. |
| Gradle unit-test suggestions | Partial | Existing broad unit-test task recommendation only; instrumentation tests are not listed as covered by it. Device/variant-specific execution needs separate approval. |
| Gradle settings/modules | Supported literals | Literal `include(":module")` and Groovy `include ':module'`, nested colon paths and nearest indexed build owners. |
| Local project dependencies | Partial | Direct literal `api`, `implementation`, `compileOnly`, `testImplementation` and `androidTestImplementation` project references; test dependency visibility is kept out of main sources. Conditional execution/variants are unknown. |
| Android resources | Partial | Own-module literal `R.type.name` references to existing unqualified `src/main/res/type/name.xml` files with a literal namespace and compatible R import. Shadowing declarations/parameters block resource attribution. |
| `.kts` | Conservative | General scripts are file-only with a limitation indicator. Build/settings scripts receive only bounded literal extraction. |
| Incremental updates | Supported | Content/classification changes, deletion and Kotlin/Gradle rename reparse; old fallback indexes upgrade by reader revision without schema migration. Fresh indexes reuse stored parse data. |
| Mixed Kotlin/Java | Boundary only | Existing Java fallback remains unchanged. Java interop imports stay unresolved; no Java implementation was added. |

JUnit support recognizes `org.junit.Test`, `org.junit.jupiter.api.Test` and
`kotlin.test.Test`, including explicit aliases and qualified annotation spellings.
Unconventional test roots with wildcard-only annotation imports remain partial.
Test-support files without executable evidence stay support files. Kotlin package
segments such as `data` do not erase a genuine Gradle test classification.

## Unsupported constructs and uncertainty

There is no Kotlin compiler/type system, receiver resolution, runtime call graph,
coverage database or Gradle evaluator. Multiplatform `expect`/`actual`, context
receivers, type aliases and skipped template expressions carry limitation records.
Complex/destructuring declaration headers, unusual escaped identifiers, generated
members, overload selection, operators, reflection, dynamic dispatch and delegated
property semantics are not proven. String-template bodies are skipped safely;
their expressions do not contribute inferred relationships.

Gradle typed project accessors, named-argument project paths, custom projectDir,
composite builds, remote artifacts, convention-plugin effects, transitive exported
visibility and variant/source-set merging remain unknown. Dynamic/custom settings
mapping blocks cross-module resolution. Groovy slashy/dynamic syntax is file-only.
Static literal references describe potential configuration relationships, not the
result of evaluating a build.

Android values/IDs, qualifier merging, styles, resource aliases, generated R classes,
SDK resources and Compose/runtime resource selection are not resolved. Resource
edges remain lexical file navigation, not proof of runtime selection.

Detected malformed or oversized source produces file-only/error evidence instead of partial
invented graph edges. Unresolved/external and ambiguous imports are recorded in
owner-local Kotlin metadata and test-impact diagnostics. Confidence is heuristic;
processing completion is not language completeness or test coverage.

## Bounds and persistence

The Kotlin reader uses a 256,000-byte source cap, 40,000 tokens, depth 128 and
2,048 declarations/reference records per file. The graph reader caps indexed files
at 5,000, records in each bounded query category at 40,000, resolution candidates
at 64 and promoted edges at 20,000. Metadata is capped at 2,000,000 bytes. Existing
scanner exclusions, containment/link checks, secret patterns, index-path safeguards,
retrieval budgets, graph traversal limits and output budgets remain active.

When topology budgets are exceeded, Kotlin graph promotion is withheld and marked
truncated. Limits were not increased to make a real-repository case pass. Analysis
is stored using existing imports/references/dependencies and `kotlin.analysis.v1`
metadata; the SQL schema remains version 2. Internal reader revision `Kotlin v1.3`
triggers a one-time reparse of unchanged older Kotlin/Gradle records. A changed
classification also triggers refresh. This is not a package release version.

## Qualification and real-source cases

Deterministic feature tests cover multi-module visibility, duplicate names and
aliases, wildcard ambiguity, nested/anonymous declarations, comments and strings,
template expressions, malformed input, Kotlin/Java boundaries, unit/instrumentation
layouts, annotation recognition, incremental rename/deletion, old-index upgrades,
containment, analysis/output bounds and both CLI/MCP identities. Existing Python,
JS/TS, Go and configuration regressions remain part of the full suite.

Two public source-only sparse checkouts were pinned before qualification:

- Android Architecture Samples: `ee66e1526b84c026615df032c705842b7d2a521f`.
  The declared `DefaultTaskRepository`, task creation and view-model symbols,
  TaskDao/NetworkDataSource dependencies and repository test were recovered.
- kotlinx.coroutines: `8de702c6c9d4767607f43e6228825c60ae1c6841`.
  A bounded common core source/test case recovered the declared CompletableJob,
  completion and launch symbols, Job.kt dependency and CompletableJobTest.

The first full kotlinx.coroutines checkout (1,106 indexed files) exceeded the
unchanged record budget and correctly promoted no Kotlin graph. This failed scope
is retained alongside the bounded case; it is not represented as successful
whole-repository graph qualification. Android has an unrelated malformed
`spotless/copyright.xml` template, reported by the existing configuration reader.

Expected evidence was authored from pinned source inspection before candidate
indexing. Initial observations exposed the Kotlin `data`-package test classification
problem; its correction and original results are retained. Baseline published-b14
symbol measurements are preserved. Candidate direct-query timings and baseline
CLI timings include different work, so no speed ratio is claimed. Fresh refreshes
reparsed zero files in both final qualified cases. Detailed timings, byte counts,
exact revisions and limitations are in the handoff/evidence, not generalized as
production guarantees. No target repository code was executed.

## Headroom and integration boundaries

Headroom received only 80 approved verbose synthetic navigation records: 21,454
reported input tokens became 1,450 output tokens, 20,004 saved (93.2%). Retrieval
returned the exact 97,901-character input. This redundant aggregate is not a compact
coding prompt. Actual provider input tokens remain unavailable; no provider cost
or Codex quota savings are claimed. Exact source, signatures, hashes, patches and
approval evidence stayed outside lossy compression. The previous sensitive-source
export denial was respected; no optional HTTP proxy was installed.

The live Engineering Loop controller is unchanged. Existing approval, command,
scope, lease, quota, review and promotion boundaries remain authoritative. No b15
release, Java or C# implementation is included.

Local final qualification: 49 focused Kotlin tests passed on Windows; full installed-b14 Linux regression passed with 641 passed and five platform skips. Ruff passed and strict mypy passed for all 44 package modules. CI retains seven job names and adds Kotlin tests to the existing Windows/Linux worker qualification. Exact-head PR CI is recorded separately in the final handoff.
