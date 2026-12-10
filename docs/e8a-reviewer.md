# EStudio private beta — independent reviewer protocol

## Scope

This is a private first-party coordinator source kit, not a complete native
installer or a public release. Trusted local Linux/X11, Python 3.11+ with Tk,
and independently installed or internally built native engines are required.
Do not install untrusted packages, open hostile CAD files, flash hardware,
dispatch manufacturing or use paid compute. No physical clearance is implied.

Verify handoff.json member hashes and the expected coordinator SHA-256 obtained
from a trusted channel. Install in a new directory:

    python3 install-coordinator.py install coordinator.zip /path/to/new/install --sha256 EXPECTED_SHA256

From that directory, use an existing disposable project directory. Supply the
actual native engine paths from your environment. FreeCAD must be the qualified
source/build layout with Pixi; KiCad must be the qualified install prefix.
For exact build instructions consult scripts/e1_build.sh and the pinned
upstream/lock.json in the private repository. The kit does not include these
engines, firmware packages, or fixtures. Record actual versions and provenance.

    python3 -m estudio.preflight PROJECT --kicad KICAD_INSTALL --freecad FREECAD_SOURCE --ngspice NGSPICE_EXEC --pio PIO_EXEC --core PIO_CORE
    python3 -m estudio.workspace PROJECT --kicad KICAD_INSTALL --freecad FREECAD_SOURCE --ngspice NGSPICE_EXEC --pio PIO_EXEC --core PIO_CORE

Presence checks do not prove native compatibility. Missing prerequisites are
blocked, not passing. Use the same trusted fixture scope as E7G; no general
engineering claims. The repository contains the native qualification scripts
and exact upstream test inputs. For the manufacturing case use disposable copies
of KiCad basic_test PCB, schematic and project; create the rectangular FCStd
fixture with NativeMechanical.fixture(BoxReview(40,25,3)) using the qualified
FreeCAD build. This is an explicitly diagnostic fixture with known electrical
findings, not a real physical assembly.

## Independent acceptance cases

1. Install in a clean directory; reject a wrong digest and an existing destination.
2. Open workspace, stage a 10 V / 1k / 1k divider, reject once, then approve and
   simulate. Verify actual solver output is 5 V midpoint and -5 mA source current.
3. Stage canonical AVR fixture 1, approve, compile, approve HEX, restart workspace,
   package firmware and export ZIP. No flashing.
4. Stage design plan, individually approve exact saved board, schematic, project,
   model and firmware source. Compile/package firmware within that graph.
5. Generate electrical diagnostics, fabrication, assembly and mechanical candidates;
   approve each receipt. Review actual outputs and native job logs.
6. Generate and approve unified candidate and readiness report; export both. Verify
   manufacturing_authorized=false and known electrical findings remain blocked.
7. Advance design fixture number to 2. Old candidate export must fail and no stale
   file may appear. Verify audit reports normal stale state separately from corruption.
8. Record responsiveness, resource measurements, UI confusion, missing features,
   installation obstacles and defects with exact steps. Do not infer performance
   from CI time alone.

Use review-report.json as a template. For each case record pass/fail/blocked,
commands, logs and artifact hashes. A pass requires actual observed evidence.
Record reviewer identity/independence and hardware/OS/runtime. Do not claim
independent testing if you participated in implementation. Submit report privately.
An AI code audit is useful but not a substitute for a human engineer's usability
pilot or physical validation. No launch approval, payment action or redistribution.
