# E8C.3–E8C.8 correction candidate

Baseline f398e3a07c6bc3394717769d6c06a72c09672930179d2c354cb28f50c5af2627.
E8B-05: persist canonical payload-derived review context in the same
transaction as staging; rederive and verify before approval. Legacy
pending receipts without preview must be rejected/re-staged. The UI
shows persistent preview and distinct journal vs saved-file state.
The preview is not a full native visual preview or authenticated signature.

E8B-06: workspace job cancellation through a supervised process group,
wall timeout, elapsed/command progress, per-process CPU/file-size/FD/core
limits and a 2 GiB logical project admission ceiling. No automatic deletion:
historical evidence and firmware job files are retained. No continuous
quota, memory/cgroup accounting, durable cancellation or recovery of
orphaned native jobs after coordinator crash. Cancellation after staging
may leave a reviewable receipt; explicit approval still required. Export
publication is not cancellable. Direct low-level adapter usage retains its
original subprocess semantics.

E8B-03: filter native worker environment, close inherited descriptors,
disable stdin and isolate process group. This is defense-in-depth, not a
filesystem/network sandbox, authenticated approver, or protection against
malicious programs. Trusted local single-user scope remains mandatory.
No credentials intentionally passed to workers. Native tools may still
access user files or network; actual containment is an outstanding gate.

E8B-07: project-local file pickers, scope/next-step hints, saved-source
impact and durable review details. Existing three-engine native UI fixture
runs again; actual via diameter change exercised in benchmark. No general
CAD editor or independent human pilot. E8C.6 remains partial.

E8C.7: compare direct native seven-layer/drill exports with manual hash
ledger versus workspace import/approval/revalidation/export, on actual
two-layer fixture and changed via diameter. Record separate wall times and
stale rejection. Workloads differ in validation/journal overhead; do not
infer human time savings or willingness to pay. Native CI pending.

E8C.8: independent reviewer instructions in e8c8-requalification.md.
No independent review performed by implementer. E8B-02 native provisioning
and E8B-04 binary distribution remain E8D blockers. E8C is not complete.
No public launch, sale, hardware flashing or manufacturing dispatch.
