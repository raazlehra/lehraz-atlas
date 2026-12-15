# Standalone Engineering Loop Integration Contract (b15)

This document defines the owner-approved integration contract for connecting `E:\Lehraz-Engineering-Loop`
to Lehraz Atlas Free `v2.0.0b15` (or `v2.0.0b14`) without modifying the live Engineering Loop controller.

## Entrypoints

- **Packaged Preflight:** `python -m repomind.worker_preflight` (also `scripts/atlas_worker_preflight.py`)
- **Packaged Discovery:** `python -m repomind.worker_discovery` (also `scripts/atlas_worker_discovery.py`)

## Trust & Version Policy

- `APPROVED_ATLAS_VERSIONS = {"2.0.0b14", "2.0.0b15"}`
- Launcher executable must be an absolute path outside the target repository, unlinked (no symlink/junction), non-wrapper (`.exe` on Windows, never `.cmd`/`.bat`), and match its approved SHA-256 digest.
- MCP `server_info.version` is validated against `APPROVED_ATLAS_VERSIONS` before any tool call.
- No target code, build script, or recommended test command is ever executed by preflight or discovery.
- Authoritative Git fallback remains active whenever Atlas is unavailable, times out, or exceeds scope/disclosure policy.
