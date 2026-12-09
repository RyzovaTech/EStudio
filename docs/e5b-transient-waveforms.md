# E5B — native transient waveform foundation

Adds bounded canonical RC charge transient analysis to the approved E5A solver adapter. Real ngspice ASCII raw output is checked for finite samples, exact units, indices, coverage, monotonicity and independent RC analytical agreement (0.2% of supply absolute tolerance). Only validated bytes are staged with exact source revision; approval remains separate. SVG renders those validated native samples. Tests use explicitly synthetic fixtures; native CI builds verified vendored ngspice once and runs both E5A and E5B with two RC revisions.

Scope: Linux trusted local solver and generated RC circuits only. No arbitrary SPICE scripts, full schematic export, AC sweeps, integrated Tk simulation controls, hardware or production qualification. SVG is a standalone view, not an embedded editor. Native CI pending.
