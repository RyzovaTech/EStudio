# E8A private beta preparation

Baseline: merged PR #28, f58ea463f061ed2d92d266e32ba4b71e42d3ece57dca36c4fbe6650ad5e9ac59.
E7G exact-head three-engine workspace qualification and CPU checks passed.
This change does not modify native engines; no redundant engine rebuild.
CI builds an exact-commit coordinator ZIP, hashes it, performs a clean
installation smoke test, and preserves a private reviewer handoff containing
installer, protocol, unfilled report template and manifest. Preflight checks
local prerequisite presence without executing native engines or writing to
the project. Two added CPU tests. Native engine provisioning remains manual.

Release blockers: complete native installer, exact shipped binary inventory
and license/redistribution compliance, dependency CVE review, native isolation,
general-purpose editor integration, independent reviewer and human engineer
pilot, supported platform matrix and pricing/founder approval. Physical
engineering qualification is outside the bounded diagnostic beta.
No public release or payment action. E8A CI pending.
