# Lehraz Atlas Free

Local-first repository intelligence for developers.

Index once. Understand everywhere.

Lehraz Atlas Free is the Apache-2.0 open-source product formerly called **RepoMind**,
under the Lehraz parent brand (`raazlehra/lehraz-atlas`). **`v2.0.0b14`** is the latest
published public beta (2026-12-09), adding Atlas-first CLI/MCP interfaces, Stage A bounded
local Go package intelligence, and Stage B bounded configuration intelligence (JSON, JSONL,
YAML, YML, TOML, XML).

Existing users keep `repomind`, `python -m repomind`, all 12 `repomind_*` MCP tools,
`.repomind` indexes/configuration and existing JSON schemas. `2.0.0b14` adds
`lehraz-atlas` (`lehraz-atlas mcp` exposing exactly 12 `atlas_*` tools) alongside `repomind mcp`
(`repomind` server and 12 legacy `repomind_*` tools). Each server exposes one namespace and
shares the same analysis implementation. Existing MCP registrations are not automatically
edited, and no legacy-interface deprecation is scheduled.
See the [compatibility plan](docs/LEHRAZ_ATLAS_PHASE1.md).
Lehraz Atlas Pro is future work, separate from the existing Free functionality.

Lehraz Atlas Free builds a persistent local index of a codebase, keeps it fresh as files change, and returns task-aware context for focused discovery. It is not a code editor, hosted service, embedding store, or replacement for reading source files. It helps developers and connected tools identify relevant files, relationships, facts, and risks before changes are made.

**Public beta downloads:** use only assets attached to this repository's
[GitHub Releases](https://github.com/raazlehra/lehraz-atlas/releases) page. Lehraz Atlas Free releases are
prerelease/hardening betas, not stable v2.0.0. Follow the
[installation guide](docs/INSTALLATION.md), and do not use plain `pip install repomind`, because
that PyPI distribution name belongs to another project.

The latest published public beta is [`v2.0.0b14`](https://github.com/raazlehra/lehraz-atlas/releases/tag/v2.0.0b14), published on
December 9, 2026 as a GitHub prerelease, not stable v2.0.0. Download the
[b14 wheel](https://github.com/raazlehra/lehraz-atlas/releases/download/v2.0.0b14/repomind-2.0.0b14-py3-none-any.whl) and verify SHA-256
`78543f62ca09604fa09e6ca833f94c40e4cbba5241ee0f2f612fbd7e775ea83e` before installation.
The [source distribution](https://github.com/raazlehra/lehraz-atlas/releases/download/v2.0.0b14/repomind-2.0.0b14.tar.gz) (SHA-256
`84e1c064381db56958d83a5858e105a10e3aea322f3979b27503d7ee3f8870f3`) and
[SHA256SUMS.txt](https://github.com/raazlehra/lehraz-atlas/releases/download/v2.0.0b14/SHA256SUMS.txt) are also published.

Historical releases remain preserved: [`v2.0.0b13`](https://github.com/raazlehra/lehraz-atlas/releases/tag/v2.0.0b13)
(`6152d1fa9761dd55662defe68a77d02cd50e7dd22bc4c013f62a1b7080601bd9`, see [b13 release notes](docs/releases/v2.0.0b13.md)
and [b12-to-b13 upgrade guide](docs/UPGRADE_B13.md)) and
[`v2.0.0b12`](https://github.com/raazlehra/lehraz-atlas/releases/tag/v2.0.0b12)
(`34c751e3ffb893bcc07403d4bdf2f6d1c5154ac04e4afcac92bbdfadcf43b827`).

Key capabilities:

- Automatic freshness
- Task-aware ContextPack
- Explainable retrieval
- Repository memory
- Caller, dependency, and impact analysis
- Bounded, change-aware test-impact analysis
- Multi-language support: Python, JavaScript, TypeScript, JSX/TSX, Go, Kotlin, Java, and C# (in `2.0.0b15` candidate), plus JSON, JSONL, YAML/YML, TOML, XML, Maven/Gradle, and .NET project metadata
- Packaged worker preflight (`python -m repomind.worker_preflight`) and scoped discovery (`python -m repomind.worker_discovery`) supporting approved `2.0.0b14` and `2.0.0b15` installations
- MCP support (`12` `atlas_*` tools via `lehraz-atlas mcp` and `12` `repomind_*` tools via `repomind mcp`)
- No cloud upload required

Lehraz Atlas Free's core analysis runs locally. During normal analysis, Lehraz Atlas Free itself does not execute
repository source, upload code, call external AI APIs, or send telemetry. An MCP client or coding
agent can separately transmit requested Lehraz Atlas Free metadata or snippets to its configured provider;
that client and provider remain separate trust boundaries.

## What Lehraz Atlas Free Is

Lehraz Atlas Free is a portable, local repository intelligence layer for developers and compatible tools. It indexes files, symbols, imports, routes, dependency edges, architecture facts, Git working-tree state, and evidence-backed repository memory into a local SQLite index under `.repomind/`.

Developers and compatible tools can query Lehraz Atlas Free through the CLI or MCP to get a compact ContextPack for a task, inspect dependency and caller relationships, retrieve bounded snippets, and reuse durable repository facts with provenance.

Lehraz Atlas Free output is guidance for discovery. The working tree remains authoritative, and source code should be inspected before making edits.

## Why Lehraz Atlas Free

Large repositories require repeated discovery of the same structure: where tests live, which files define routes, what symbols call each other, whether saved changes made the index stale, and which files are likely relevant to a task.

Lehraz Atlas Free focuses on reusable, local, deterministic signals:

- changed files are detected by hash;
- unchanged files are not reparsed during normal refresh;
- context is ranked for a specific task;
- ranking can explain why files were selected;
- repository memory is tied to evidence paths and staleness state;
- token and context metrics are reported as local estimates, not billing claims.

## Installation

Python 3.11 or newer is required.

Install the [published b14 wheel](https://github.com/raazlehra/lehraz-atlas/releases/download/v2.0.0b14/repomind-2.0.0b14-py3-none-any.whl) in an isolated environment after
verifying its checksum. Windows PowerShell:

~~~powershell
$WheelPath = (Resolve-Path "C:\Downloads\repomind-2.0.0b14-py3-none-any.whl").Path
$Expected = "78543f62ca09604fa09e6ca833f94c40e4cbba5241ee0f2f612fbd7e775ea83e"
if ((Get-FileHash -LiteralPath $WheelPath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Expected) { throw "Lehraz Atlas wheel checksum mismatch" }
python -m venv .venv
& ".\.venv\Scripts\python.exe" -m pip install $WheelPath
& ".\.venv\Scripts\lehraz-atlas.exe" --version
& ".\.venv\Scripts\python.exe" -m repomind --version
~~~

The expected version is `Lehraz Atlas Free 2.0.0b14 (formerly RepoMind)`. The [installation guide](docs/INSTALLATION.md)
contains the corresponding Linux download/checksum commands and the tested-platform limits.

Do **not** use plain `pip install repomind`: that distribution name on PyPI currently resolves
to a different project. Select an actually published beta from the canonical
[GitHub Releases](https://github.com/raazlehra/lehraz-atlas/releases) page, install its exact wheel,
and verify the SHA-256 published for that asset. The historical
[`v2.0.0b13`](https://github.com/raazlehra/lehraz-atlas/releases/tag/v2.0.0b13) and
[`v2.0.0b11`](https://github.com/raazlehra/lehraz-atlas/releases/tag/v2.0.0b11) hashes remain distinct.

For contributors working from a trusted checkout:

```powershell
python -m pip install -e ".[dev]"
```

The base package includes the local MCP server dependency. The local wheel can be installed
with `[watch]` or `[treesitter]` extras; this keeps package resolution tied to the downloaded
artifact instead of the unrelated PyPI project. Without `watchdog`, `repomind watch` is
unavailable, but retrieval-time freshness checks still work. In `2.0.0b13`, without
compatible Tree-sitter grammars, built-in deterministic JavaScript and TypeScript parsers remain
active, but bounded JavaScript/TypeScript fixture-reference analysis is disabled. Download and
checksum-verify the exact GitHub Release wheel as described in
[Installation and lifecycle](docs/INSTALLATION.md), then install that local artifact with the
optional extra after downloading and verifying the published wheel:

```powershell
& "C:\Tools\LehrazAtlas\Scripts\python.exe" -m pip install "C:\Downloads\repomind-2.0.0b14-py3-none-any.whl[treesitter]"
```

`lehraz-atlas doctor` (or `repomind doctor`) reports whether the backend is active.

See [Installation and lifecycle](docs/INSTALLATION.md) for exact Windows and POSIX commands,
checksum verification, optional-extra syntax, local builds, upgrade behavior, and
uninstall/reinstall details.

## Quick Start

> **Primary vs. legacy CLI:** `v2.0.0b14` exposes `lehraz-atlas` (`12` `atlas_*` MCP tools) alongside compatible `repomind` / `python -m repomind` (`12` `repomind_*` MCP tools). On historical `v2.0.0b13`, use `repomind`.

```bash
cd existing-repository
lehraz-atlas init
lehraz-atlas status
lehraz-atlas context "fix authentication refresh token bug"
lehraz-atlas context "fix authentication refresh token bug" --explain --format markdown
lehraz-atlas memory list
lehraz-atlas map --depth 3 --symbols
```

Useful follow-up queries:

```bash
lehraz-atlas stats
lehraz-atlas symbol AuthService.login --format json
lehraz-atlas callers AuthService.login
lehraz-atlas dependencies backend/auth.py
lehraz-atlas impact AuthService.login
lehraz-atlas snippets AuthService.login
```

Manual memory can be added when a human knows an important repository convention:

```bash
lehraz-atlas memory add --category architecture --source backend/services/payments.py "All payment state transitions go through PaymentService."
lehraz-atlas memory validate
lehraz-atlas memory stale
```

All commands above also work with the legacy `repomind` and `python -m repomind` entry points. Most read commands accept `--format text`, `--format markdown`, or `--format json`. Use `-C PATH` or `--repository PATH` from outside a repository.

## How It Works

Lehraz Atlas Free separates static repository discovery from task-time retrieval:

```mermaid
flowchart LR
    Repo["developer repository"] --> Scan["scanner / parsers"]
    Scan --> Index["local SQLite index"]
    Repo -. saved changes .-> Fresh["automatic freshness"]
    Fresh --> Index
    Index --> Retrieve["explainable retrieval"]
    Task["coding task"] --> Retrieve
    Retrieve --> Pack["ContextPack"]
    Pack --> API["CLI / MCP"]
```

For a fuller public-facing architecture diagram, see [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

The scanner honors `.gitignore`, `.repomindignore`, and optional `.repomind.toml` settings. It excludes generated directories, binaries, oversized files, environment files, keys, and obvious credential paths by default.

The index stores metadata and relationships, not whole source files or whole ASTs. Level 3 context and `snippets` read bounded source directly from the working tree when requested.

Common CLI commands (`lehraz-atlas` in the candidate, or `repomind` in both `b13` and the candidate):

| Command | Purpose |
|---|---|
| `lehraz-atlas init [path]` | Create and populate an index |
| `lehraz-atlas refresh` | Hash and reparse created or modified files; remove deleted files |
| `lehraz-atlas status` | Show index, working-tree, freshness, and memory counts |
| `lehraz-atlas stats` | Show repository intelligence metrics |
| `lehraz-atlas context "task"` | Retrieve task-specific context |
| `lehraz-atlas memory add/list/show/remove/validate/stale` | Manage local repository memory |
| `lehraz-atlas map` | Print a compact repository map |
| `lehraz-atlas symbol SYMBOL` | Show symbol signatures and locations |
| `lehraz-atlas callers SYMBOL` | Show statically detected callers |
| `lehraz-atlas dependencies TARGET` | Show outgoing file or symbol dependencies |
| `lehraz-atlas impact TARGET` | Estimate direct, indirect, test, route, and UI impact |
| `lehraz-atlas test-impact [FILES...]` | Build a bounded, evidence-backed test plan for changes |
| `lehraz-atlas snippets SYMBOL` | Read bounded working-tree snippets |
| `lehraz-atlas audit [path]` | Generate a deterministic repository audit |
| `lehraz-atlas watch` | Debounce filesystem changes and refresh proactively |
| `lehraz-atlas doctor` | Run actionable diagnostics |
| `lehraz-atlas install-codex` | Install Atlas-first Codex skill and `AGENTS.md` guidance |
| `lehraz-atlas mcp` | Run the local `lehraz-atlas` MCP server (`atlas_*` tools) |

Optional `.repomind.toml`:

```toml
[repomind]
exclude = ["examples/legacy/**"]
include = ["docs/architecture.custom"]
context_budget = 2000
watch = false
languages = ["python", "typescript", "tsx"]
max_file_size = 1000000
generated_directories = [".git", ".repomind", "node_modules", "dist", "build", "target"]
secret_patterns = [".env", ".env.*", "*.pem", "*.key", "credentials*", "secrets*"]
```

`generated_directories` and `secret_patterns` replace their defaults when configured, so keep entries you still want excluded. `.git` and `.repomind` remain hard exclusions.

## Change-Aware Test Impact

Analyze dirty working-tree changes, explicit repository-relative files, or a Git base:

```bash
lehraz-atlas test-impact -C . --format markdown
lehraz-atlas test-impact app/services.py frontend/src/api.ts -C . --format json
lehraz-atlas test-impact -C . --base main --format json
```

The report separates discovery, static relationship evidence, recommended command data,
and unknown coverage. It classifies each JavaScript/TypeScript test independently and groups
recommendations by nearest owning `package.json`, framework, and script.
Python targets are grouped by their nearest project/test configuration boundary; support
files such as `conftest.py`, fixtures, factories, helpers, and servers are indexed as
dependency evidence but are not emitted as direct pytest targets.

Analysis is bounded by configurable graph, impacted-area, test, command, evidence, and
output limits. Every bounded collection reports totals, returned counts, its applicable
limit, and whether it was truncated. JSON uses the stable
`repomind.test-impact.v1` schema and repository-relative paths by default.

Test-impact is strictly analysis-only. The CLI and MCP return recommended command strings,
argument arrays, and repository-relative working directories as data; Lehraz Atlas Free never runs
those commands or repository test code. A developer or trusted automation must separately review,
approve, and execute recommendations in an appropriately trusted environment.

Since `2.0.0b12`, Lehraz Atlas Free recognizes Node.js built-in `.mjs` test suites, bounded multiline static
imports, and tightly constrained source-anchored `.json`/`.jsonl` fixture references when the
optional Tree-sitter backend is active. These relationships remain structural evidence, not
runtime coverage. Wrapper-based fixture data flow remains unsupported.

In `2.0.0b13`, component-aware matching and shared-harness recovery improve
Python/TypeScript selection. Go changed test files are recognized, but Go dependency graphs,
runner integration and native test selection remain unsupported; production coverage is unknown
and no Go test command is fabricated. Pinned benchmarks and platform qualification limits
are documented in the [b13 notes](docs/releases/v2.0.0b13.md).

In published `v2.0.0b14`:

- **Stage A bounded Go intelligence**: package/import extraction, local `go.mod` and
  `go.work` relationships, package-level test selection, and data-only `go test`
  command recommendations (`commands_executed: false`). It runs no Go tooling, downloads
  no modules, and keeps runtime coverage unknown; missing/ambiguous manifests, build
  constraints, cgo, and external imports remain explicit. See [Go capabilities and limits](docs/B14_GO_INTELLIGENCE.md).
- **Stage B bounded configuration intelligence**: static schema and file-reference links for
  JSON, JSONL, YAML, YML, TOML, and XML paired with source-anchored Python and JS/TS config
  readers without network access, unsafe YAML constructors, XML DTD/entity expansion, or
  guessing from generic string literals. See [Configuration capabilities and limits](docs/B14_CONFIG_INTELLIGENCE.md).

See the [sanitized sample test-impact report](docs/SAMPLE_TEST_IMPACT_REPORT.md) for a
reproducible synthetic example and guidance on interpreting evidence and limits.

## Automatic Freshness

Lehraz Atlas Free read commands check saved working-tree changes before reading the index:

```text
save source -> retrieval request -> freshness check -> incremental refresh if needed -> current context
```

This applies to `context`, `map`, `symbol`, `callers`, `dependencies`, `impact`, `test-impact`, `snippets`, and MCP/service equivalents. Saved changes can be reflected without a Git commit, manual refresh, watch mode, or Lehraz Atlas Free restart.

Watch mode is optional and proactive. It is useful when you want the index updated soon after filesystem events, but retrieval correctness does not depend on it.

If a changed file has a parser error, unaffected files remain usable. The structured freshness payload reports `partial`, and CLI read commands warn rather than presenting stale symbols from the broken file as current.

## ContextPack

`lehraz-atlas context` (or `repomind context`) returns a task-aware ContextPack. It includes deterministic intent labels, architecture facts, relevant repository memory, ranked files, primary and related file groups, tests, symbols, relationships, routes, likely modification areas, budget state, freshness state, and provider-neutral metrics.

```bash
lehraz-atlas context "fix login bug" --budget 1000
lehraz-atlas context "fix login bug" --mode minimal
lehraz-atlas context "fix login bug" --mode balanced
lehraz-atlas context "fix login bug" --mode deep
lehraz-atlas context "fix login bug" --level 2 --format json
```

Context modes are approximate presets:

- `minimal`: about 750 estimated tokens
- `balanced`: about 2000 estimated tokens
- `deep`: about 5000 estimated tokens

Context levels:

- Level 1: architecture, memory, ranked files, symbols, relationships, likely modification area
- Level 2: Level 1 plus signatures, imports, and nearby dependency details
- Level 3: Level 2 plus selected bounded source snippets

Token counts are local character-based estimates. They are not provider tokenizer counts or billing-token values.

## Repository Memory

Repository Memory stores durable local facts about a repository. It is evidence-backed, freshness-aware, and agent-neutral. It is not generic chat memory, embeddings, generated architecture prose, a secret store, or a hosted profile.

Automatic memory is conservative. Lehraz Atlas Free persists facts only when they come from deterministic indexed evidence such as manifests, configuration, route/test layout, architecture facts with file evidence, and strong source markers. Automatic records store source paths, optional source symbols, an evidence hash, category, confidence, timestamps, source type, and status.

Manual memory is explicit and marked `manual`:

```bash
lehraz-atlas memory add --category architecture --source backend/services/payments.py "All payment state transitions go through PaymentService."
lehraz-atlas memory list --category architecture --format json
lehraz-atlas memory show <key-or-id>
lehraz-atlas memory remove <key-or-id>
lehraz-atlas memory validate
lehraz-atlas memory stale
```

Automatic memory can move through freshness states:

```text
same evidence hash -> valid
changed evidence hash -> needs_validation
missing deterministic fact or evidence -> stale
manual memory -> manual
```

Normal task retrieval includes only relevant `valid` and `manual` memory by default. Stale and uncertain automatic memory is not surfaced as valid context.

## Explainable Retrieval

Use `--explain` when you need ranking diagnostics:

```bash
lehraz-atlas context "fix refresh token" --explain --format markdown
lehraz-atlas context "fix refresh token" --explain --format json
```

Explanations can include path, symbol, lexical, graph, route, dependency, test, task-intent, Git freshness, and bounded memory signals. Memory influence is intentionally capped below exact source, path, symbol, route, and graph evidence.

Budget fitting removes lower-priority records first instead of blindly truncating rendered text.

## Dependency / Impact Analysis

Lehraz Atlas Free stores conservative static relationships for imports, calls, inheritance, routes, and test targets. Relationship confidence is stored with evidence so unresolved or uncertain references do not become invented edges.

```bash
lehraz-atlas callers AuthService.login
lehraz-atlas dependencies backend/auth.py
lehraz-atlas impact AuthService.login
lehraz-atlas snippets AuthService.login
```

Static analysis is intentionally conservative. Dynamic dispatch, reflection, runtime-generated imports, dependency injection, and framework magic may require normal source inspection.

## Supported Languages

First-class extraction:

- Python: AST-backed classes, functions, methods, decorators, signatures, constants, imports, calls, inheritance, and common decorator routes.
- JavaScript, TypeScript, JSX, TSX: imports, exported declarations, functions, classes, interfaces, types, enums, arrow functions/components, inheritance/implementation, lexical calls, and common router calls. With the `treesitter` extra, Tree-sitter supplies declaration spans while deterministic extraction retains relationship evidence.

Conservative fallback extraction:

- Java, Rust, C#, C, and C++

Bounded local Go extraction (`2.0.0b14` candidate):

- Package clauses, imports, declarations, local module/workspace relationships,
  package test evidence and package command planning. This is not a Go type checker,
  build-system evaluator, call graph, runtime-coverage measurement or command executor.

Bounded configuration intelligence (`2.0.0b14` candidate, see [docs/B14_CONFIG_INTELLIGENCE.md](docs/B14_CONFIG_INTELLIGENCE.md)):

- JSON, JSONL, YAML, YML, TOML, and XML explicit schema/file references, manifest links
  (`tsconfig.json`, `package.json`, `docker-compose*.yml`, `pyproject.toml`, `Cargo.toml`,
  `pom.xml`), and source-anchored Python/JS readers without network access, unsafe YAML/XML
  constructs, or guessing from arbitrary string literals.

Additional basic file recognition:

- Ruby, PHP, Swift, Kotlin, Scala, shell, SQL, common manifests, configuration files, and documentation files.

## MCP Integration

Lehraz Atlas Free can run as a local MCP server for coding agents. On `2.0.0b14`+, use the Atlas-first server (`lehraz-atlas` exposing 12 `atlas_*` tools):

```powershell
& "C:\path\to\lehraz-atlas-venv\Scripts\lehraz-atlas.exe" mcp
```

For `v2.0.0b13` or legacy `repomind_*` integrations, run:

```powershell
& "C:\path\to\repomind-venv\Scripts\python.exe" -m repomind mcp
```

The MCP server uses stdio transport and exposes status, context, stats, memory, symbol, callers, dependencies, impact, bounded test impact, snippets, refresh, and map tools.

Typical Atlas-first MCP flow:

1. Call `atlas_status` (or legacy `repomind_status`).
2. Call `atlas_context` with `level=1` for the task (or legacy `repomind_context`).
3. Inspect actual source before editing.
4. Use `atlas_memory`, `atlas_symbol`, `atlas_dependencies`, `atlas_callers`, `atlas_impact`, `atlas_test_impact`, or `atlas_snippets` when deeper detail is useful.

See [docs/MCP.md](docs/MCP.md) for Codex, Antigravity, GitHub Copilot, VS Code, and Claude Code configuration guidance, legacy compatibility, and validation boundaries.

## Stats / Metrics

`lehraz-atlas stats` (or `repomind stats`) reports local repository intelligence metrics:

```bash
lehraz-atlas stats --format json
```

Metrics include indexed files, symbols, routes, relationships, memory counts, represented text bytes, estimated repository tokens, token-estimation method, last refresh, and freshness reuse counts.

Context metrics include candidate files considered, files returned, rendered context bytes, estimated context tokens, requested budget, truncation state, retrieval latency, and file/context-volume reduction percentages. These are local estimates for observability and comparison, not provider billing claims.

## Benchmarks

Run deterministic fixture benchmarks:

```bash
python -m benchmarks.run_benchmark --format markdown
python -m benchmarks.run_benchmark --format json --output benchmark.json
```

The benchmark harness measures indexing duration, incremental reuse, memory validation timing, selected files, output bytes, approximate tokens, retrieval latency, index size, and expected-file recall on small synthetic fixtures. See [BENCHMARKS.md](BENCHMARKS.md).

Historical beta.8 validation reported 12/12 expected benchmark files retrieved with mean expected-file recall of 1.000. Benchmark results are fixture measurements, not universal performance or savings claims.

## Privacy / Security

Lehraz Atlas Free is local-first by default:

- no repository source execution by test-impact; it returns command recommendations as data only;
- no network requests by Lehraz Atlas Free core during normal indexing or retrieval;
- no cloud uploads, telemetry, or external AI API path in Lehraz Atlas Free core.

MCP clients and coding agents are separate applications. They may send metadata, command data,
or snippets requested from Lehraz Atlas Free to their configured model/provider. Review the client's
configuration and provider privacy terms before exposing a sensitive repository.

The SQLite index may contain repository paths, symbol names, signatures, short docstrings,
dependency evidence, architecture facts, Git state, and repository memory metadata. Treat
`.repomind/` as potentially sensitive local metadata and do not normally commit it.

Manual memory is user-provided content and can itself contain sensitive information; secret-like
source-path checks do not sanitize its value.

See [SECURITY.md](SECURITY.md).

## Limitations

- Lehraz Atlas Free is not a coding agent and does not edit code.
- Static analysis can miss dynamic language behavior, reflection, runtime-generated imports, dependency injection, and framework magic.
- Test-impact recommendations are evidence-based suggestions and are not guaranteed to find every relevant test or risk.
- Fixture-reference analysis requires the optional Tree-sitter backend, accepts only constrained source-anchored paths, and does not follow arbitrary wrapper-based data flow.
- Structural test relationships do not establish runtime test coverage; coverage remains unknown unless provided separately.
- Confidence labels are heuristic summaries of available static evidence, not calibrated probabilities.
- Truncated collections and lower-bound counts must be interpreted using the report's completeness and truncation metadata.
- Lehraz Atlas Free does not provide security certification or replace a dedicated security review.
- Agent-generated conclusions based on Lehraz Atlas Free output still require developer review.
- JavaScript and TypeScript extraction is deterministic structural extraction, not a full compiler frontend.
- Fallback-language extraction is intentionally shallow.
- Architecture detection reports manifest/config evidence and can be incomplete.
- Repository Memory is conservative and may omit useful facts unless they can be tied to strong indexed evidence or added manually.
- Automatic memory can require validation after evidence changes.
- Approximate token counts are not provider tokenizer or billing values.
- Lehraz Atlas Free does not guarantee AI credit savings, token savings, or performance outcomes across arbitrary repositories.
- `.repomind/` indexes are local caches and should not normally be committed.

## License

Lehraz Atlas Free is licensed under the [Apache License 2.0](LICENSE).

## Roadmap

Planned work is tracked in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Near-term areas include broader parser coverage, richer deterministic architecture detection, additional MCP ergonomics, more benchmark fixtures, and continued hardening of repository memory validation.

The roadmap does not require embeddings, external LLM calls, cloud APIs, vector databases, hosted services, UI, accounts, or telemetry.

## Contributing / Beta Testing

Lehraz Atlas Free is in beta. Useful feedback includes:

- repositories where retrieval selects confusing files;
- missing static relationships or language constructs;
- memory facts that should be detected but are not;
- stale documentation or unclear CLI behavior;
- benchmark cases that represent real maintenance tasks.

For development:

```bash
python -m pytest
python -m ruff check repomind tests tools benchmarks scripts
python -m mypy repomind
python -m build
```

See [ARCHITECTURE.md](ARCHITECTURE.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [SECURITY.md](SECURITY.md).
