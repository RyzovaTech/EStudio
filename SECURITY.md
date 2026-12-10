# EStudio security boundary

Private engineering candidate. Report suspected vulnerabilities privately to the
repository maintainers using the existing private project communication channel.
Do not publish private project documents or credentials in public issue reports.

Supported qualification so far is trusted local Linux/X11, a trusted operator,
a trusted native runtime and trusted input project files. Process separation,
SQLite receipt hashes and safe path handling are not an OS sandbox or identity
authentication. CAD macros and scripts, toolchains, plugins, model files and
engine parsers can execute code or process complex inputs. Do not open hostile
documents or run untrusted projects in the current runtime. No automatic
device flashing or production dispatch.

Current controls: exact source pins, vendored blob verification, bounded
artifact transfer, no-follow paths, no-overwrite export, FCStd envelope
checks, revision-bound receipts and project audit. Residual issues include
dependency CVEs, native parser isolation, authenticated review, packaging and
update signatures, resource limits and first-party UI fault recovery. Reported
CI passes are not a security certification.
