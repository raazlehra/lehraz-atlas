# b15-B worker discovery adapter

`scripts/atlas_worker_discovery.py` is a standalone, advisory discovery adapter
using the installed published b14 CLI/MCP server. It accepts a coding task and
approved scope without expected source or test files. Atlas core, package version,
public MCP tool IDs, published artifacts and the live Engineering Loop are unchanged.

## Request and execution

The six required JSON fields are `repository`, `commit`, `task`, `allowed_scope`,
`budget`, and `deadline_seconds`. `commit` is the full approved lowercase Git ID.
Scope rules are normalized repository-relative files or directory prefixes ending
in `/`; `.` explicitly approves the whole source-only checkout. Optional
`protected_scope` excludes paths even when an allowed prefix contains them.

```json
{
  "repository": "/approved/disposable/source-checkout",
  "commit": "FULL_APPROVED_COMMIT_ID",
  "task": "Trace authentication session verification and potentially affected tests",
  "allowed_scope": ["app/", "tests/", "config/"],
  "budget": 2000,
  "deadline_seconds": 60,
  "protected_scope": ["app/private/"]
}
```

```text
python scripts/atlas_worker_discovery.py --request APPROVED_REQUEST.json --atlas ABSOLUTE_APPROVED_B14_EXE --atlas-sha256 APPROVED_LAUNCHER_SHA256 --route hybrid --evidence-dir LOCAL_DIRECTORY_OUTSIDE_TARGET
```

The launcher must match the approved installation hash and be outside the target;
MCP also verifies the reported b14 server version. Launcher verification alone does
not authenticate an interpreter or dependency tree: provision a trusted installation
or immutable worker image. The request is not an authorization token. The owner must
already approve the source-only disposable checkout and hold its exclusive lease.

The adapter verifies the checkout root, exact HEAD, clean tracked/staged state and
absence of unexpected nonignored untracked files. Expected files are discovered,
not supplied. Git commands are passive and bounded using the b15-A runner; source
blobs are read from the pinned commit and parsed without executing target code.
The work deadline prevents starting further queries; bounded process termination
can add cleanup time. Do not use this script as an OS/network security sandbox.

## Output and local evidence

The compact one-line JSON handoff has schema `atlas.worker-discovery.v1`:

- `status`: `PASS`, `FALLBACK` or `BLOCKED`. PASS means usable scoped advisory data,
  not retrieval correctness, code coverage or an approval gate result.
- `binding`: approved repository, commit, allowed scope and protected scope.
- `sources` and `tests`: discovered paths with pinned Git blob identities. Tests are
  potentially relevant; no suggested test or command is executed.
- `symbols`: bounded file/name/location records, from Git AST projection or Atlas.
- `relationships`: deduplicated directed `source` → `target` edges, kind and query
  origin. Dependency, caller and impact queries feed this common graph.
- `components`: potentially affected directory components derived from those paths.
- `provenance`: pinned Git authority and the local raw-evidence manifest digest.
- `confidence`, `freshness`, `unsupported`, `truncated`, and `advisory_only`.

Confidence is descriptive/heuristic, not a calibrated probability. Freshness is
rechecked through b14 and Git. The wrapper reports its selection/budget limits and
upstream context/test-impact truncation. Deeper queries are deliberately selective,
not an exhaustive repository graph. Python AST projection is a bounded fallback;
unsupported projection formats are identified rather than executed or invented.

Raw Atlas results and Git evidence records, a manifest, the full handoff and metrics
remain under per-request local evidence directories outside the target. Agents use
`eligible_navigation(handoff)`, schema `atlas.worker-navigation.v1`, which excludes
commit/blob hashes, signatures and exact approval evidence. Exact approved source
retrieval remains the owner's existing Git workflow.

The byte cap is based on actual serialized handoff bytes (`budget * 4`, with a
minimum supported budget of 256). Token estimates are explicitly UTF-8 bytes/4,
not provider usage. `raw_response_bytes` in local metrics counts serialized local
evidence records (including arguments and Git metadata), not network/wire bytes.

Scope filters constrain emitted files, symbols, relationships and tests. Atlas's
existing context tool still operates on the approved repository/index, so provision
only approved source material; this wrapper does not authorize indexing unapproved
content. Ineligible Atlas candidates may occur in owner-local raw evidence and are
not passed to coding agents.

## Routing and measured efficiency

- `git`: bounded Git grep and exact-commit show, with deterministic Python
  symbol/import projection for a machine-readable baseline.
- `atlas`: b14 task context followed by selective dependencies, symbol/callers,
  impact and test-impact queries. It retains Git fallback when Atlas is unavailable.
- `hybrid`: Git first for simple explicit known-file lookups; otherwise combines
  Atlas candidates with Git discovery. It does not expand approved scope.

`MCPAtlas` lazily starts a persistent local stdio session. Reuse it for serialized
requests on one event-loop task within the worker's approved lifetime, and close
it at the end. Do not use one mutable worker concurrently. On a timeout, close the
owning session before reuse. The public CLI benefits from one MCP process across
its deeper queries; a long-lived owner can also reuse it across tasks/repositories.

Fresh indexes are reused. There is no explicit refresh call for a fresh index;
existing b14 read APIs retain their own freshness checks. Missing indexes initialize
once without `--force`. The adapter does not cache away Git revision/scope checks,
replace Atlas core freshness logic, or introduce a background service.

## Fixed comparative evaluation

`tests/fixtures/worker_discovery/expected.json` declares twelve tasks across two
synthetic repositories. Expected files, tests and import edges were manually
established from the authored source before evaluation. Canonical expected-evidence
SHA-256 is `83ab0482a34b7859b2d6cbd1a0e851fb467676fac8a3c8b163a11a0c52782d95`.
Categories cover symbol lookup, unknown-file discovery, dependencies, authentication,
API flow, configuration impact, test-impact planning and multi-component changes.

Each platform ran three trials per task/method: 108 requests, rotating method order.
All requests passed. Index setup is recorded separately; request times include Git
validation, local evidence writes and any lazy MCP startup. Each Atlas/hybrid method
started one persistent MCP server across its requests. A is a reproducible Git
discovery baseline, not timing instrumentation of the live controller or a human.

| Platform | Git median | Atlas median | Hybrid median |
| --- | ---: | ---: | ---: |
| Windows | 2,958.358 ms | 4,490.686 ms | 4,552.341 ms |
| Linux | 223.151 ms | 613.811 ms | 574.318 ms |

Accuracy and normalized bytes were identical across the two platform runs:

| Method | Source precision / recall | Test precision / recall | Median navigation bytes |
| --- | ---: | ---: | ---: |
| Git | 0.7111 / 1.0000 | 0.6944 / 0.8750 | 832.5 |
| Atlas | 0.6472 / 0.9306 | 0.6111 / 1.0000 | 1,314.5 |
| Hybrid | 0.6111 / 0.9722 | 0.4583 / 1.0000 | 1,500.0 |

Each method matched all 33 declared relationship instances across its three trials.
The oracle covers specified import edges, not all call-site/UI/runtime behavior.
Precision is against the declared set; unlisted candidates may still be relevant.
The same normalized schema is used for each method, but different returned content
is not equivalent evidence. A separate common-evidence projection is byte-identical
across all three methods; no savings are claimed on that equal payload.

On three same-task transport checks, sources, tests, symbols and relationship
evidence matched between CLI and MCP. One CLI run versus three-run MCP medians gave
observed CLI/MCP time ratios of 1.56–1.92 on Windows and 5.07–6.58 on Linux. Those
are limited observations, not general speed guarantees. Repeated CLI used 23 tool
processes for those three tasks. Persistent MCP removes repeated Atlas startup;
Git subprocesses and b14's own freshness scans remain. No core performance
architecture change is justified by this evidence.

Reproduce the evaluation after provisioning the approved installed b14 launcher:

```text
python scripts/benchmark_worker_discovery.py --atlas ABSOLUTE_APPROVED_B14_EXE --output LOCAL_RESULTS.json --trials 3 --compare-cli
```

## Headroom qualification

Only an approved verbose synthetic navigation aggregate (108 records) was sent to
Headroom. It contained no exact source, patches, hashes, signatures or approval proofs.
The actual per-call receipt reported 59,624 input tokens → 4,600 output tokens,
55,024 saved (92.3%), transform `router:smart_crusher:0.08`. Retrieval returned the
exact original 249,728-character input. The optional HTTP proxy was not installed;
its configured endpoint remains unreachable, while offline compression worked.

This highly redundant aggregate is not an individual compact coding handoff. Its
ratio does not establish fidelity or savings for production coding prompts. Shared
service/subsidiary counters and tool-estimated dollar savings are not attributed as
actual provider usage. Actual provider input tokens are null: no provider transport
was authorized or called. The prior sensitive-source export denial was respected.
Exact source and proofs remain outside lossy compression; compression failure must
retain the original bounded navigation text.

## Engineering Loop shadow qualification

`request_from_context` binds the existing `worktree_path`, pinned commit,
`provider_disclosure_paths`, protected paths and remaining monotonic controller
deadline. `shadow_context(..., policy=owner_policy)` requires the existing owner
policy to approve every path, checks bindings and produces only an additional
`EligibleDiscovery(text=...)` value in a copy of the original context.

The standalone harness passed with actual `orchestrator.provider_egress` classes
from Loop commit `90a48eb4b0b8c856eb00a82cdc475cd178b1985e`, interface-file SHA-256
`264eb1f647e4477fd44aca12eb3b3c2a07c8fa3a4e8ed255cda91344ab24bef5`.
All existing fields remained unchanged, owner-policy rejection was verified, and
exact hashes/signatures/source stayed outside navigation. No controller instance,
dispatch, provider call, worker lease, quota reservation or promotion was started.

A future controller integration is a separate approval item. Its owner should hold
one serialized session per approved worker lifetime, revalidate live interface
revision, preserve exact Git source/excerpts and bindings, optionally compress only
eligible navigation, retain Git on unavailable/unsupported discovery, and preserve
all command permissions, leases, reservations, review gates and promotion rules.

## Validation, closure and limits

Local b15-B qualification: 18 focused Windows tests pass; full Linux regressions
pass with 586 passed and five Windows-only skips. Ruff passes; mypy passes for all
42 unchanged package modules. CI runs focused installed-b14 tests and twelve-task
evaluation on Windows and Ubuntu, plus the existing regression and quality jobs.

b15-A PR #25 was reviewed, marked ready and squash-merged at
`3c849cdd23509deea07519776cd3072a08f5d135`; its tree exactly matches the reviewed head.
[Post-merge main CI](https://github.com/raazlehra/lehraz-atlas/actions/runs/49340278247)
passed all seven jobs. One corrected controlled Windows diagnostic preserved tests
and sandbox controls, removed inherited overrides and isolated HOME/TEMP. It yielded
544 passed, nine skips, 18 failures and four errors: eight prior Git-config cascade
failures cleared, while nine other existing tests were denied fixture-index writes
outside writable roots. No new product regression was established; full Windows
certification is unavailable. An initial wrong-CWD launch was discarded and aborted.

Remaining limits: static synthetic evaluation does not establish broad real-project
accuracy, test coverage or provider savings; the existing Windows environment remains
limited; Headroom's HTTP proxy remains unavailable; live controller/provider integration
is not authorized by this work. Git is the recommended fast default for known-file
or strong lexical lookups. Use selective Atlas enrichment for uncertain discovery
or test planning; hybrid trades broader recall for more candidates/bytes and is not
a universal winner on this evaluation.

No b15 release, Kotlin/Java/C# feature, compatibility-interface change or live
controller modification is included.

## Owner-review corrections (b15-B final)

Hybrid now retains ranked Git evidence before Atlas enrichment and ranks package
initializers below substantive lexical candidates, using the same six-source and
context limits. MCP clients are published only after version validation. Rejected
clients close; initialization failures leave no reusable client; request failures
and cancellation invalidate and close the session in its owning task. Git fallback
remains available within the approved deadline. Six focused regressions cover
ranking at two budgets, repeated version rejection, initialization, timeout/retry
and Git fallback. Windows focused qualification passed 24 tests.

The original benchmark remains unchanged. One new Windows trial repeated all
12 tasks and three methods (36 requests; none blocked). Task t03 hybrid now retains
`app/inventory/reserve.py` and no `__init__.py` source candidate. Hybrid aggregate
source recall increases from 0.9722 to 1.0000, precision from 0.6111 to 0.6250;
test recall remains 1.0000. Median normalized bytes increase from 1,500 to 1,573.5.
One-trial repeat latency is not a controlled estimate of speed improvement over
the original three-trial medians. See `docs/evidence/b15-b/owner-review.json`.
