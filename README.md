# EStudio — native electronics engineering workspace

**One Studio. Complete Engineering.**

EStudio combines vendored KiCad, FreeCAD, ngspice and PlatformIO Core with a local Python coordination layer. The goal is native editing continuity, revision-aware engineering workflows and validated local artifacts, not replacement CAD engines or solvers.

## Current private engineering status

- E1–E4: pinned upstream sources, Linux native build/workspace fixtures, durable SQLite bridge, guarded artifact transfer and board-to-mechanical Live Link controls.
- E5: bounded native DC/RC simulation, AVR builds, ERC/DRC, pin and component comparison, shared revision workflows.
- E6: native fabrication, assembly, mechanical and firmware candidate packages; shared source graph, electrical diagnostics and fail-closed readiness reporting. E6E readiness integration subsequently passed the bounded E7 native regression.
- E7: production qualification in progress. E7G bounded manufacturing graph and export controls passed native UI qualification. Native editor integration remains Linux/X11 fixture scope; general-purpose editor integration is incomplete. No general-purpose engineering suite or physical manufacturing authorization.

## Developer checks

Requires Python 3.11+ and the repository's actual vendored source tree for fixture tests.

```sh
python -m unittest discover -s tests -v
python -m estudio.demo
python -m estudio.audit /path/to/project.sqlite
```

The audit command opens an existing project database read-only, reports integrity and stale state separately, and exits nonzero for integrity failures. It does not repair data or certify engineering safety. Native qualification workflows and engine build recipes live in `.github/workflows/` and `scripts/`. See [architecture](docs/architecture.md), [upstreams](docs/upstreams.md) and [E7A audit](docs/e7a-audit.md).

## Private beta

See [reviewer protocol](docs/e8a-reviewer.md). The first-party coordinator kit requires separately provisioned trusted native engines. No full native installer or public distribution qualification yet.

## Distribution boundary

Private development candidate. Intended direction: open source, one-time paid official distribution, no mandatory subscription. Original EStudio code is licensed under [MPL 2.0](LICENSE), with [explicit scope](LICENSING.md); vendored engines retain their upstream terms. Redistribution compliance, installer, supported platform matrix, pricing and release require separate qualification and founder approval. No device flashing, purchases, manufacturing dispatch or live sales.
