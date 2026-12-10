# E7B — MPL 2.0 and security/dependency qualification

Founder decision: original EStudio code uses MPL-2.0. The full SPDX license
text is included in LICENSE; LICENSING.md and local directory notices define
scope without modifying vendored engines or invalidating existing compiler
cache recipes. No Exhibit B incompatibility designation. Existing third-party
notices are preserved.

Root vendor licenses were inspected at the E7A merged baseline:
KiCad GPL 3 family, FreeCAD LGPL 2.1 family, ngspice Modified BSD with mixed
terms (including GPL/LGPL/MPL), PlatformIO Core Apache 2.0. These are root
license summaries, not exhaustive per-file conclusions. A Python inventory
checks root license bytes against the exact vendor manifest and emits
candidate notice paths with hashes and pinned commits. It deliberately
does not classify every license or certify redistribution. The existing
vendor verification remains authoritative for full tracked blob integrity.

Dependency review: current native build recipes use distro-resolved apt
packages for KiCad/ngspice; FreeCAD uses pinned Pixi environment and records
its package list; PlatformIO builds a wheel, resolves Python dependencies and
downloads separately pinned firmware platform/toolchain packages. Native
builds record system packages and relevant dependency lists. These are not
yet a final installer SBOM, complete CVE scan, or reproducible redistribution
bundle. E7E must inventory exact shipped binaries/libraries, toolchain and
assets, licenses, corresponding source/build scripts and distribution
notices; E7F must qualify actual release artifacts and security findings.

Security changes: reject unsafe, duplicate, conflicting, encrypted and
unsupported FCStd archive members before native transfer. This is envelope
hardening, not archive extraction or a CAD security sandbox. Added regression
coverage and source notice inventory CI. First-party code only; no upstream
changes. No complete CVE scan or binary license clearance has been performed.
Final legal review of distribution boundaries and rights is outstanding.
Public repository publication, signing, installer distribution, payments and
release remain unauthorized. CPU CI pending.

Reference: https://www.mozilla.org/en-US/MPL/2.0/ and
https://www.mozilla.org/en-US/MPL/2.0/FAQ/
