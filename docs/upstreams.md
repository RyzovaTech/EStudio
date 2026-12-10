# Upstream inventory and redistribution review

| Candidate | Role | Official source / docs | Preliminary license status |
|---|---|---|---|
| KiCad | Schematic, PCB, ERC/DRC, fabrication export | https://gitlab.com/kicad/code/kicad ; https://docs.kicad.org/10.0/en/cli/cli.html | Audit exact source and libraries separately |
| ngspice | Simulation, already integrated in KiCad | https://www.kicad.org/discover/spice/ ; https://ngspice.sourceforge.io/ | Audit exact source, dependencies and models |
| FreeCAD | Parametric mechanical CAD and enclosure | https://github.com/FreeCAD/FreeCAD | LGPL family; confirm pinned notices and dependencies |
| PlatformIO Core | Firmware build/toolchain orchestration, not an embedded editor | https://github.com/platformio/platformio-core | Apache 2.0 for Core; separately audit toolchains/packages |

Prefer actual native KiCad/FreeCAD document workflows first. Evaluate KiCad StepUp as a compatibility baseline, not a novelty claim. Firmware editor/debugger selection remains open. Exact source pins and vendored file inventory are now recorded in `upstream/lock.json` and `upstream/vendor-manifest.json`; native Linux build fixtures have been qualified. A redistributable bundle is not yet certified. Do not choose a final Estudio license until exact integration boundaries and upstream obligations are reviewed. One-time paid distribution does not restrict users' open-source redistribution rights.
