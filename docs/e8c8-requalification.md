# E8C.8 independent requalification protocol

After CI passes and the correction PR is merged, use the exact merge revision
and corresponding beta kit from the E0 workflow. Verify tree identity and
artifact digests; do not use earlier E7G or E8B artifacts as current tests.

Repeat E8B-01 newline-only saved-file reproduction, then real via diameter
change, no stale export and successful regeneration. Restart with a staged
native receipt and inspect the persisted preview; tamper/missing preview
must fail closed. Independently test cancellation, process reaping, timeout,
environment filtering, storage admission and stale/corruption distinction.
Check the documented security and retention limitations. Run the exact
CPU suite; distinguish native tests executed from hosted evidence.
Review the benchmark commands and measure a trusted engineer's actual
workflow versus native tools plus Git/hash ledger on a supported machine.
Do not treat scripted elapsed time as human productivity evidence.

Return finding-by-finding status (closed, partial, open, blocked), reproduction
commands and evidence hashes, separate private beta and commercial GO/
CONDITIONAL GO/NO-GO. AI review is not human acceptance. No writes to repo,
paid compute, flashing, manufacturing, release or fabricated evidence.
