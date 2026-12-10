# Architecture and engineering gates

Reference: RyzovaTech/Mosaic `docs/integration.md` — independent native document ownership, shell-controlled navigation, versioned bridge, staged native qualification, typed references and no silent source mutation. Reference only; no Mosaic or ArtCraft code copied.

## Product boundary
- One native user-facing workspace, not a launcher. Preserve full native editing tools and formats in each engine.
- Separate engine runtimes and adapters initially; choose native embedding mechanism only after platform trials. A shared process is not required. Do not assume X11 reparenting is portable or production-safe.
- Estudio owns project identity, sessions, navigation, dependencies, revision metadata, typed transfers, transaction recovery, cross-engine evidence and release packaging. Engines remain authoritative for domain-specific checks and saved native data.
- Read-only observation by default. No silent cross-engine edits; show changes, obtain user approval, stage results, validate and commit or roll back. Never claim success after an ambiguous acknowledgement.
- Separate process boundaries are architectural, not a security sandbox or blanket license exemption. Pin sources and licenses, audit build and dependency redistribution before shipping.
- No live hardware flashing, purchasing or manufacturing dispatch in initial scope. Software-only fixture qualification first. No new domain solver or CAD engine.

## Proposed milestones
| Gate | Required evidence |
|---|---|
| E0 | Architecture, upstream candidates, testable revision contract, explicit limitations |
| E1 | Pin exact upstream commits, source/asset/license inventories, independent reproducible builds, platform assessment |
| E2 | Native shell plus two actual embedded/hosted editor surfaces: KiCad and FreeCAD, create/open/save/close, independent document state, input/clipboard/focus, error and shutdown proofs |
| E3 | Versioned typed bridge and project persistence, path validation, staged atomic publication, transaction recovery, stale acknowledgments rejected |
| E4 | Board-to-enclosure STEP transfer using actual engine outputs; unit/origin/coordinate checks, native open/save evidence, stale revision propagation, explicit user review |
| E5 | Actual schematic/PCB ERC/DRC and simulation results, firmware build via existing toolchain, pin/interface mapping as reviewable evidence; no flashing |
| E6 | Coherent software-only manufacturing package: Gerber/drill, BOM, enclosure outputs, firmware binary; manifest of exact source revisions, checksums, native validation and explicit release approval |
| E7 | Native UX/performance and fault recovery across supported OS, independent engineer pilot, compliance and signed reproducible packaging |
| E8 | Founder-approved one-time paid official distribution, open-source license compliance and support/update terms |

The E0 in-memory reference remains a separate contract example. E1–E6 have since added bounded native Linux fixtures and a durable journal; see the individual milestone documents and E7A audit for exact qualification limits. Current engineering evidence is not general production or physical qualification.
