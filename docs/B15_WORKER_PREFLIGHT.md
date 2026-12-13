# b15-A: Partner worker preflight integration

This checkpoint adds an offline compatibility probe and its qualification tests.
It uses the installed published **2.0.0b14** CLI. It does not change the Engineering
Loop controller, package version, public interfaces, release artifacts or tags.
It never imports target application code, executes suggested tests, or calls a
model provider. PASS qualifies one declared source-to-test discovery task only.

## Provenance

The supplied Partner patch passed `git apply --check` on main
`cda64a98514323b4b6902f6b8714e43dc783a503`, then was applied in
the isolated `codex/b15-a-worker-preflight` branch. Partner's eight Linux results
are input evidence, distinct from the checks repeated for this branch.

Input ZIP SHA-256:
`930a75ea744c16b5e1322a517e2692895b0d46edff131aeff7415aab3ae07a94`.
Patch SHA-256:
`ec9538f9b099a69df156f048b462cfff0383c8c5132cd3c51395b65df0e15261`.
The published wheel SHA-256 is
`78543f62ca09604fa09e6ca833f94c40e4cbba5241ee0f2f612fbd7e775ea83e`.

## Run

Provision the CLI from that verified wheel in a trusted installation outside the
target checkout. Record its platform-specific launcher SHA-256 in the worker's
approved installation manifest. Supply that approved digest; hashing an arbitrary
untrusted program does not establish trust. The interpreter, installed modules,
Git and inherited system environment must also be trusted. Prefer a pinned,
read-only worker image. The probe is not an OS security sandbox.

```powershell
python scripts/atlas_worker_preflight.py --atlas $approvedAtlasExe `
  --atlas-sha256 $approvedLauncherSha256 --repo $disposableSourceCheckout `
  --expected-commit $approvedFullCommit --disposable `
  --task 'Inspect fee receipt allocation and related tests' `
  --source backend/app/services/fees.py `
  --test backend/tests/test_fee_integrity.py `
  --test backend/tests/test_fee_postgres_concurrency.py
```

Run again to qualify refresh. PASS exits 0; BLOCKED exits 2 with a bounded JSON
summary. Usage errors retain argparse's exit 2. Keep logs outside the target.
The timeout covers subprocess work; bounded termination cleanup can add time.

## Review and boundaries

- stdout and stderr are drained concurrently with a 256,000-byte retention cap
  per stream and 4 KiB read chunks. Overflow or deadline expiry terminates the
  process tree/group. Child output and error text are not echoed into reports.
- The launcher must be an absolute regular file outside the target, match its
  approved SHA-256 before every invocation, and report the expected b14 version.
  Windows shell wrappers are rejected; commands use argument arrays, never a shell.
- Git is resolved outside the target. Inherited `GIT_*`, `PYTHONPATH` and
  `PYTHONHOME` overrides are removed; Python user-site loading is disabled. Git
  hooks, fsmonitor and configured clean/process filters are neutralized for checks.
- Require the checkout root, full pinned HEAD, clean tracked/staged state and no
  unexpected nonignored untracked files. Expected source/tests must be regular,
  tracked, normalized relative paths. Reject linked ancestors, Windows reparse
  points and hard-linked files. Do not use an owner's active checkout.
- Reject tracked `.repomind` data, linked index/SQLite sidecar paths and incomplete
  existing indexes. Existing valid indexes use refresh without `--force`.
  Tests verify manual-memory rows, index identity, and byte-for-byte preservation
  of the staged Git index on rejection. Corrupt-index refresh fails closed.
- Require healthy nonempty status, no pending indexed changes, supported complete
  test-impact output, fresh analysis, expected context source, and structural
  evidence connecting every declared test to that source. Recheck Git at the end.

Use an exclusive disposable worker lease. These checks cannot eliminate concurrent
filesystem replacement races or authenticate a mutable interpreter/dependency tree.
Ignored files are not a data-safety guarantee: provision source-only input using
an explicit allowlist before invoking Atlas. No original project data is needed.

## Quality and regression integration

The default pytest configuration includes Partner's script test file, so it is
not silently omitted by the existing `tests/` discovery setting. Set `ATLAS_EXE`
to enable the real installed-wheel integration cases. Without it those cases
explicitly skip; resource/path boundary tests still run.

```text
python -m pytest scripts/test_atlas_worker_preflight.py tests/test_worker_preflight_bounds.py -ra
python -m ruff check .
python -m mypy repomind
python -m pytest -ra
```

The CI `worker-preflight-b14` job runs Ubuntu and Windows with a separate b14
environment. It downloads the published wheel, verifies the fixed hash, and tests
the installed executable rather than an editable candidate. Existing quality,
artifact, compatibility, upgrade/rollback and regression jobs remain in place.

Local validation: the 28 preflight/boundary checks pass on Windows and Linux.
The full Linux suite passes with 568 passed and five Windows-only junction skips.
Ruff passes on both platforms; mypy passes for all 42 package source files.
The clean-main Windows baseline reproduces 17 failures, four errors, 519 passes
and seven skips in this managed environment. Failures include Windows environment
variable length limits, sandbox link/process restrictions, and a later cascade
from inherited Git configuration. Full Windows regression certification remains
blocked by that environment; the dedicated installed-b14 probe qualification is
separate and passes. The final candidate has 545 passes, nine skips and exactly
the same 17 failing and four erroring test names as clean main. Two new checks
skip under managed-sandbox link restrictions; both pass in the dedicated Windows
qualification. Machine-readable candidate results are in
[the validation evidence](evidence/b15-a/validation.json).

## School pilot and comparison

Approved local source repository: the existing School fee-roster qualification
repository, with origin `instances/school-c1-candidate` in the local Loop workspace.
Selected commit: `3ed9a5cc08e719c293234bc4a8d4f8c7aeb45fd0`, tree
`b852a76d1e41dac3045e9142dc2cedee30e08648`.
Although the commit message says in progress, retained `compatibility/baseline-v2.json`
binds it to successful SQLite (60), PostgreSQL (6), browser (11), build, compile
and Ruff checks. Later roster task output was rejected or failed qualification;
it was not substituted for this known qualified baseline. This is source revision
selection, not product acceptance or approval to rerun the live Loop.

The disposable checkout uses a sparse allowlist of Python application source,
Python synthetic tests, pytest configuration, AGENTS.md and .gitignore. No existing
database, environment file, browser data fixture, credential or student record is
materialized. The original School checkout is unchanged. The Linux worker has no
network, a read-only root and input mounts, all capabilities dropped, and a writable
temporary source copy. The Windows probe uses the permanent installed b14 environment;
Linux uses the same wheel installed in a retained local validation image.

The Linux preflight image digest is
`sha256:8205ebc139d0c967c1a708f23bd95e5aaa58909e9d0c511c5b7f88c04ab2c926`;
the separate image with the full project's parser/quality dependencies is
`sha256:f161627070819770bb678e27c3a0acbda193fdb2b5730ee4085a95705b895363`.

`scripts/benchmark_worker_preflight.py` reproduces the static comparison on this
source-only checkout. It first qualifies the probe twice, then measures five warm
runs of context plus test-impact against Git symbol/import discovery. Its output
must be outside the target. It does not execute School tests or open databases.
The benchmark task names `amount_paid`, `receipt_out` and `receipt_pdf` in the fee
service. The independently inspected direct-import set has exactly two test files.

| Platform | Atlas median | Git median | Atlas raw bytes | Git raw bytes |
| --- | ---: | ---: | ---: | ---: |
| Windows | 3,248.734 ms | 501.406 ms | 46,701 | 112 |
| Linux | 1,191.188 ms | 20.897 ms | 46,408 | 112 |

Both methods retrieve the declared source and both tests: source recall 1/1 and
test recall 2/2. Both select exactly the two declared structural tests. Atlas
returns seven source candidates, giving 1/7 precision against the narrow single
source declaration; Git returns one (1/1). Other Atlas candidates may be useful
context and were not adjudicated as false positives. Normalized file-list handoffs
are 347 bytes for Atlas and 145 bytes for Git. Raw Atlas JSON includes richer
explanations and evidence, so raw-byte comparisons do not compare equal content.
These are one-task, warm CLI wall times, not broad accuracy or coverage results.
No latency, byte, provider-token or Codex quota savings are demonstrated here.

Actual Headroom aggregate-measurement telemetry: one compression, 182 input tokens,
182 output tokens, zero saved, strategy `router:noop`, zero estimated cost saved.
Its configured proxy is unreachable. Automatic approval review rejected full-source
compression as a sensitive-source export; only aggregate measurements were sent.
Exact source, patches, approved excerpts and qualification proofs stay local and
outside compression. This does not validate a provider transport integration.

## Engineering Loop integration plan (future approval only)

1. Preserve current plan admission, approved source/tree and file/excerpt hashes,
   signed scope, worker isolation, quota reservations, reviewer reserves and ledger
   settlement. Acquire the existing exclusive lease before discovery.
2. Provision only approved source and synthetic fixtures in a disposable checkout
   pinned to the approved full commit. Bind wheel hash, launcher hash, interpreter
   and immutable image digest in the worker installation manifest.
3. Run preflight outside the target with a bounded budget and deadline. Retain
   version, commit, fresh-index evidence, result sizes and timings. PASS permits an
   advisory Atlas discovery handoff only; it grants no new file or execution scope.
4. On BLOCKED, timeout, missing evidence, stale revision or unsupported output,
   retain the exact existing Git discovery path. Read the actual Git blobs at the
   approved revision and verify disclosure/excerpt hashes. If Git cannot satisfy
   those bindings, stop through the current gate; do not silently weaken scope.
5. Keep Atlas summaries and optional Headroom navigation separate from exact
   approved source excerpts, tests, patches, signatures and receipts. Compression
   failure falls back to the original bounded navigation text. Measure the actual
   transport payload before claiming any savings.
6. Feed candidates into the existing selection/review process. Preserve architect,
   implementation, independent code/security reviews, command allowlists and
   receipts, SQLite/PostgreSQL/browser/build/static gates, commit-bound acceptance,
   dependency propagation and authenticated promotion. Atlas never selects a gate
   to skip, authorizes a command, changes scope, or accepts a product revision.
7. A later controller PR needs explicit approval and its own qualification:
   successful and failing fallback paths, stale/dirty/relinked inputs, identical
   gate behavior, no exact-excerpt compression, measured end-to-end provider usage,
   and verified reservation settlement. This PR does not change the controller.
