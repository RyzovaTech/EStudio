# E1 — upstream qualification, started 2026-12-07

E0 baseline: ee8681a729ffe9f94f39ef8f810ab5b4a7a8dde82cdb194b609ec299f4b4f25c (both CI events passed 12 tests). E1 is stacked on E0, not a merge approval.

## Selected baseline
Stable release candidates: KiCad 10.0.8 (official GitLab tag; full commit from source mirror), FreeCAD 26.3, ngspice 47 (official SourceForge tag; full commit from GitHub mirror), PlatformIO Core 6.2.0. See upstream/lock.json. Canonical tag equality is checked by CI; mismatch blocks the job. No moving branch or unverified fallback.

Sources: https://gitlab.com/kicad/code/kicad/-/tags ; https://github.com/FreeCAD/FreeCAD/releases/tag/26.3 ; https://sourceforge.net/p/ngspice/ngspice/ci/ngspice-47/tree/ ; https://github.com/platformio/platformio-core/releases/tag/v6.2.0 .

## Scope and evidence
- The source step fetches a new checkout, confirms exact commit and records tree identity, tracked license/notice hashes, gitlinks and candidate asset paths. No engine code is changed or vendored.
- The independent build step attempts a source build and a basic version/runtime smoke. ngspice additionally checks a real 5 V resistor-divider result. PlatformIO builds a wheel and invokes its CLI; it does not yet compile target firmware.
- Linux is the first qualification environment. Ubuntu package dependencies are resolved at run time and captured on successful builds; this is not a fully locked or reproducible toolchain. KiCad and FreeCAD distribution build dependencies may differ from the pinned upstream versions; failures are blockers, not waived. Submodule and all transitive dependency licenses remain separate gates.
- No claims of native embedded GUI, full engineering correctness, commercial readiness, Windows/macOS qualification, or physical safety. No upstream bug fixes without a reproduced issue.
- Record failed job logs and do not move E1 to complete until all independent builds and source/license reviews pass. Large builds may require dedicated runners and a pinned dependency environment.
- License inventory is evidence only: KiCad has multiple license files, FreeCAD has a root license plus dependencies, ngspice has COPYING and component terms, PlatformIO Core has its own license separate from toolchains. Review actual texts, source disclosure obligations, third-party assets, trademarks and redistribution before public distribution. One-time official paid builds must preserve applicable redistribution rights.

Manual local execution (Linux): python3 scripts/e1_source.py ENGINE /tmp/estudio-ENGINE /tmp/estudio-evidence/ENGINE.json ; bash scripts/e1_build.sh ENGINE /tmp/estudio-ENGINE /tmp/estudio-build-ENGINE . Build script uses sudo apt on disposable Ubuntu runners only; do not run on a personal production host.

## State at implementation
Exact release candidates selected; canonical checkout, build jobs, and legal review pending until verified by evidence. Native shell remains E2.

## FreeCAD build-environment correction
First FreeCAD run (47780552770, job 146498205345) verified the pinned commit and inventory (15 notice files, 2657 candidate assets, 5 gitlinks), but Ubuntu 26.04 apt build-dep returned exit 100: Unable to find a source package for freecad. The pinned upstream's pixi.toml, pixi.lock and .github/workflows/sub_buildPixi.yml specify Pixi 0.82.1 and release configure/build/install tasks. Use the exact upstream-pinned setup action, locked environment and these tasks, retaining source pin, GUI binary check and installed CLI smoke. Record dependency inventory and lockfile hashes. No source code patch, skipped build, or binary substitution. This correction is pending actual CI validation.

## E1B — qualify the committed source trees
E1A run 47784293607 verified 43,566 ordinary files (KiCad 18,420; FreeCAD 17,938; ngspice 4,613; PlatformIO 2,595), including expanded gitlinks, no LFS placeholders; fresh checkout passed. E1B uses the committed blobs and manifest to materialize exact bytes and modes into disposable per-engine build trees. No upstream engine clone or submodule fetch. FreeCAD uses the upstream release CMake preset directly, because submodules are already expanded. External toolchain packages still need downloads. KiCad run 47783671443 failed at wxWidgets library discovery after SPNAV was installed; add the missing candidate GTK3 webview development package and explicit component check. This is a proposed correction, pending CI. All original build/runtime checks remain required. Prior ngspice and PlatformIO source builds passed, FreeCAD was still running. E1B requires fresh green builds from Estudio's own sources; do not equate source-import success with integration or legal qualification.
