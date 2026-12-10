# E7A — first-party architecture audit and initial hardening

Baseline: 005f1ce199bfa54b1715f88663d520b4c2e0e6dc737a86879e8d82f39994a629 (merged PR 24).
Scope: first-party repository inventory, README/architecture/upstream documentation, durable bridge and transfer implementation, native host and Live Link public interfaces and panel code, existing CPU workflow and bridge tests. This is a targeted internal audit, not exhaustive independent review of vendored engines or every adapter.

| Finding | Priority | Disposition |
|---|---|---|
| Dependencies checked exact revision numbers but not all transitive payload hashes | High | Fix: read and verify each unique dependency, including current target before deduplication |
| Committed approval replay returned a revision number without rechecking the published payload | High | Fix: compare exact published kind, digest, lineage and bytes; historical replay remains historical |
| No operator command to assess entire project history and journal integrity | High | Add read-only SQLite snapshot audit, graph cycle/missing dependency and receipt coverage checks; normal stale states reported separately |
| Root README and upstream docs still described E0-only capabilities | Medium | Updated scope and real limitations |
| Native host uses X11/Tk and fixture controls; later adapters have no complete integrated product UI | High | Open, E7C |
| Current trusted-local model is not hostile-document isolation; approval digest is not authentication | High | Open, E7B |
| Native test workflows are branch-specific; no single current production qualification matrix | High | Open, E7F; E6E updated native readiness still pending |
| No root release license, installation package or verified redistribution inventory for shipped binaries/dependencies | High | Open, E7B/E7E; review pinned upstream notices and toolchain obligations |
| Domain validators remain intentionally bounded fixtures; no general physical manufacturing clearance | High | Open, scope and independent review required |

Three added bridge regressions and four audit tests. The audit does not modify or repair logical database contents, authenticate approvals, detect malicious coordinated rewriting of hashes, or prove engineering correctness. SQLite may need normal WAL shared-memory access. Full history audit is proportional to stored payload volume and graph size; transitive checksum verification adds I/O, to measure in E7D. No engine rebuild for this first-party data-layer change; native regression must run at E7F. CPU CI pending. No commercial release or distribution changes.
