"""E6E readiness assessment, not manufacturing authorization.

The current bounded native adapters cannot verify external physical evidence.
Submissions are recorded, digest-bound, and explicitly remain unverified.
Approving a report acknowledges its exact bytes; it cannot authorize production.
"""
import base64
import binascii
import json
from .bridge import digest, encode, identity, revision
from .core import ContractError
from . import manufacturing
from .transfer import TransferRoot

REQUIRED={
    "cam_geometry":"Independent complete CAM artwork, drill and stack-up review",
    "assembly_process":"Manufacturer-specific centroid, parts and assembly review",
    "mechanical_fit":"Measured or independently qualified board/enclosure fit and tolerances",
    "firmware_hardware":"Hardware execution, pin mapping and electrical behavior tests",
    "production_review":"Independent engineering and manufacturing sign-off",
}
EVIDENCE_LIMIT=1024*1024
SCOPE="diagnostic readiness report; NOT manufacturing clearance"


def reference(ref):
    if not isinstance(ref,(list,tuple)) or len(ref)!=3:
        raise ContractError("invalid readiness artifact reference")
    key,rev,sha=ref
    identity(key)
    revision(rev,1)
    if not isinstance(sha,str) or len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha):
        raise ContractError("invalid SHA-256 reference")
    return key,rev,sha


def current(b,ref,kind,parents):
    key,rev,sha=reference(ref)
    row=b.latest(key)
    if (row is None or row["kind"]!=kind or row["rev"]!=rev or row["digest"]!=sha
            or json.loads(row["inputs"])!=parents):
        raise ContractError("wrong or stale readiness input: "+key)
    b.dependencies(key,kind,rev,parents)
    return b.read(key,rev)


def candidate_snapshot(b,refs,candidate,box,fw):
    refs=manufacturing.normalized(refs)
    candidate=reference(candidate)
    deps={v[0]:v[1] for v in refs.values()}
    if candidate[0] in deps:
        raise ContractError("candidate must be distinct")
    data=manufacturing.snapshot(b,refs)
    raw=current(b,candidate,"manufacturing-bundle",deps)
    canonical,meta=manufacturing.package(data,refs,box,fw)
    if raw!=canonical or meta["manufacturing_authorized"] is not False:
        raise ContractError("candidate is not the exact validated non-authorizing package")
    return meta


def evidence_bytes(candidate,gate,reviewer,payload):
    candidate=reference(candidate)
    if gate not in REQUIRED:
        raise ContractError("unknown external readiness gate")
    identity(reviewer)
    if not isinstance(payload,bytes) or not 0<len(payload)<=EVIDENCE_LIMIT:
        raise ContractError("invalid evidence size")
    return encode({"schema":1,"candidate":list(candidate),"gate":gate,
                   "claimed_reviewer":reviewer,"verification":"unverified",
                   "sha256":digest(payload),"bytes":len(payload),
                   "payload_base64":base64.b64encode(payload).decode("ascii")}).encode()


def submit_evidence(b,refs,candidate,target,expected,*,box,fw,gate,reviewer,payload):
    """Record a claimed submission, not authenticated identity or verified evidence."""
    candidate=reference(candidate)
    identity(target)
    revision(expected)
    with b.atomic():
        candidate_snapshot(b,refs,candidate,box,fw)
        if target in {candidate[0]}|{v[0] for v in refs.values()}:
            raise ContractError("evidence identity must be distinct")
        data=evidence_bytes(candidate,gate,reviewer,payload)
        deps={candidate[0]:candidate[1]}
        b.dependencies(target,"manufacturing-evidence",expected,deps)
    return b.stage(target,"manufacturing-evidence","estudio",data,expected=expected,inputs=deps)


def decode_evidence(raw,candidate,gate):
    if len(raw)>2*EVIDENCE_LIMIT:
        raise ContractError("oversized encoded evidence")
    try:
        obj=json.loads(raw)
        payload=base64.b64decode(obj["payload_base64"],validate=True)
        if raw!=evidence_bytes(candidate,gate,obj["claimed_reviewer"],payload):
            raise ValueError("noncanonical or mismatched evidence")
        return {k:obj[k] for k in ("claimed_reviewer","verification","sha256","bytes")}
    except (ValueError,TypeError,KeyError,binascii.Error) as exc:
        raise ContractError("invalid evidence record: "+str(exc)) from exc


def assessment(b,refs,candidate,evidence,box,fw):
    """Call inside a bridge transaction. No caller-supplied pass flags."""
    candidate=reference(candidate)
    meta=candidate_snapshot(b,refs,candidate,box,fw)
    if not isinstance(evidence,dict) or set(evidence)-set(REQUIRED):
        raise ContractError("unexpected readiness evidence gate")
    used={candidate[0]}|{v[0] for v in refs.values()}
    deps={candidate[0]:candidate[1]}
    gates={
        "package_integrity":{"status":"pass","basis":"exact current source graph and nested revalidation"},
        "electrical_rules":{"status":"blocked" if meta["summary"]["electrical"]["blocked"] else "pass",
                            "basis":"bounded native ERC/DRC and connectivity report",
                            "findings":meta["summary"]["electrical"]},
    }
    for gate,description in REQUIRED.items():
        entry={"status":"missing","required":description}
        if gate in evidence:
            ref=reference(evidence[gate])
            if ref[0] in used:
                raise ContractError("duplicate readiness evidence identity")
            used.add(ref[0])
            raw=current(b,ref,"manufacturing-evidence",{candidate[0]:candidate[1]})
            entry.update(status="submitted-unverified",artifact=list(ref),
                         submission=decode_evidence(raw,candidate,gate))
            deps[ref[0]]=ref[1]
        gates[gate]=entry
    blockers=[gate for gate,item in gates.items() if item["status"]!="pass"]
    # All external evidence gates deliberately require future independent
    # qualification. Neither a submitted file nor report approval clears them.
    return {"schema":1,"scope":SCOPE,"candidate":list(candidate),
            "manufacturing_authorized":False,"state":"blocked","gates":gates,
            "blockers":blockers,"candidate_blockers":meta["blockers"]},deps


def stage_report(b,refs,candidate,evidence,target,expected,*,box,fw):
    identity(target)
    revision(expected)
    with b.atomic():
        report,deps=assessment(b,refs,candidate,evidence,box,fw)
        if target in deps or target in {v[0] for v in refs.values()}:
            raise ContractError("report identity must be distinct")
        b.dependencies(target,"readiness-report",expected,deps)
    r=b.stage(target,"readiness-report","estudio",encode(report).encode(),expected=expected,inputs=deps)
    return r,report


def export_report(b,root,name,refs,candidate,evidence,report_ref,*,box,fw):
    with b.atomic():
        report,deps=assessment(b,refs,candidate,evidence,box,fw)
        approved=current(b,report_ref,"readiness-report",deps)
        if approved!=encode(report).encode():
            raise ContractError("approved readiness report differs from current assessment")
        key,rev,sha=reference(report_ref)
        with TransferRoot(root) as files:
            return files.export(b,key,rev,name,expected_digest=sha)
