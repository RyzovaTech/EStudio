# E8C.1–E8C.2 — Saved-file freshness and dependency impact

Independent E8B finding E8B-01 (High, reproduced): after a newline-only PCB
save, the previous approved fabrication ZIP was still labelled current and
exportable until a new source revision was approved. Baseline exact merge
fc4eb04379360a417421ddc8c1c09bfab9155ac2cf6ca6e651b8c7fc4751b135.
This change retains immutable journal snapshots but adds workspace-only,
transactional saved-path/hash context on staged receipts and approved
revisions. Approval rechecks file bytes and dependency origins. Workspace
native input resolution and current export recheck saved bytes; the guarded
export repeats the check inside the existing publication transaction.
Missing, changed, unsafe, untracked or invalid source context blocks current
operations. Legacy workspace file sources must be explicitly re-staged;
identical bytes may deduplicate the revision while attaching a new approved
origin. Direct trusted lower-level Bridge calls retain snapshot semantics.
No retrospective deletion or replacement of already exported packages.

The workspace inspector separates journal status from saved source status,
exposes the exact transitive affected artifacts and recorded paths/hashes;
select an artifact to view its dependency impact. Changes to a shared design
plan conservatively affect all descendants, not a claim of physical causality.
This is on-demand saved-file checking, not continuous watching, unsaved editor
buffer detection, or an atomic lock with external editors. Do not edit during
publication; a write after the final check is still possible. Local metadata
is not signed/authenticated; trusted single-user boundary remains.
Historical export is not exposed in the workspace. Other E8B findings
(E8B-02–07) remain open except the initial impact presentation here.

Six CPU regressions and a native KiCad reproduction based on Astra's
newline-only save; require stale export refusal before approval, continued
refusal by journal lineage after approval, and successful regeneration.
Native workflow reuses the existing KiCad cache and earlier diagnostics,
fabrication and assembly regression. No public release or sales. CI pending.
