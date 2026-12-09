"""E5E: explicit cross-engine review of one approved design snapshot.

Trusted coordinator; graph consistency is not electrical equivalence, ERC,
DRC, pin mapping, hardware certification or manufacturing authorization.
"""
from dataclasses import dataclass
import json
from .bridge import digest, identity, revision, encode
from .core import ContractError
from .firmware import AVRFixture
from .transient import RCTransient

# Each key names one distinct artifact in this deliberately bounded workflow.
GRAPH={
    "design":("design-review",()),
    "board":("pcb",("design",)),
    "step":("step",("board",)),
    "model":("enclosure",("step",)),
    "circuit":("spice-deck",("design",)),
    "wave":("simulation",("circuit",)),
    "source":("firmware-source",("design",)),
    "hex":("firmware-hex",("source",)),
    "package":("firmware-bundle",("hex",)),
}
OUTPUTS=("model","wave","package")


@dataclass(frozen=True)
class DesignReview:
    number: int
    width_mm: int
    volts: int
    resistance_ohm: int
    capacitance_nf: int

    def __post_init__(self):
        if (not all(type(x) is int for x in (self.number,self.width_mm,self.volts,
                                             self.resistance_ohm,self.capacitance_nf))
                or not 20<=self.width_mm<=100):
            raise ContractError("invalid bounded design")
        self.circuit()
        self.firmware()

    def circuit(self):
        return RCTransient(self.volts,self.resistance_ohm,self.capacitance_nf/1e9)

    def firmware(self):
        return AVRFixture(self.number)

    def payload(self):
        return encode({"schema":1,"scope":"joint software fixture only","number":self.number,
                       "width_mm":self.width_mm,"height_mm":25,"volts":self.volts,
                       "resistance_ohm":self.resistance_ohm,
                       "capacitance_nf":self.capacitance_nf}).encode("ascii")

    def board(self):
        # Same bounded board geometry previously qualified in E4A.
        return f'''(kicad_pcb (version 20241229) (generator "pcbnew")
 (general (thickness 1.6)) (paper "A4")
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (setup (pad_to_mask_clearance 0))
 (gr_rect (start 100 80) (end {100+self.width_mm} 105)
  (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
)'''.encode()


def keys(mapping):
    if not isinstance(mapping,dict) or set(mapping)!=set(GRAPH):
        raise ContractError("exact workflow roles required")
    result={role:identity(key) for role,key in mapping.items()}
    if len(set(result.values()))!=len(result):
        raise ContractError("duplicate workflow identity")
    return result


def _snapshot(bridge,mapping,review):
    if type(review) is not DesignReview:
        raise ContractError("explicit design review required")
    rows={role:bridge.latest(key) for role,key in mapping.items()}
    missing=[role for role,row in rows.items() if row is None]
    if missing:
        return {"state":"missing","roles":missing}
    evidence={}
    for role,(kind,deps) in GRAPH.items():
        row=rows[role]
        expected={mapping[d]:rows[d]["rev"] for d in deps}
        actual=json.loads(row["inputs"])
        if row["kind"]!=kind or set(actual)!=set(expected):
            return {"state":"wrong-lineage","roles":[role]}
        if actual!=expected:
            return {"state":"stale","roles":[role]}
        data=bridge.read(mapping[role],row["rev"])
        canonical={"design":review.payload,"board":review.board,
                   "circuit":review.circuit().deck,"source":review.firmware().source}
        if role in canonical and data!=canonical[role]():
            return {"state":"wrong-design","roles":[role]}
        evidence[role]={"artifact":mapping[role],"kind":kind,
                        "revision":row["rev"],"sha256":digest(data),"inputs":actual}
    return {"state":"current","artifacts":evidence}


def status(bridge,mapping,review):
    mapping=keys(mapping)
    with bridge.atomic():
        return _snapshot(bridge,mapping,review)


def stage_review(bridge,mapping,target,expected,*,review):
    mapping=keys(mapping)
    identity(target)
    revision(expected)
    if target in mapping.values():
        raise ContractError("review must use separate identity")
    with bridge.atomic():
        state=_snapshot(bridge,mapping,review)
        if state["state"]!="current":
            raise ContractError("workflow not current: "+state["state"])
        # All roles, including source design, are explicitly bound. Stage
        # rechecks these exact revisions after the snapshot transaction.
        deps={v["artifact"]:v["revision"] for v in state["artifacts"].values()}
        data=encode({"schema":1,"scope":"joint fixture lineage review; no release approval",
                     "artifacts":state["artifacts"]}).encode("ascii")
    return bridge.stage(target,"workflow-review","estudio",data,expected=expected,inputs=deps)


def read_current_review(bridge,mapping,target,expected_rev,expected_digest,*,review):
    mapping=keys(mapping)
    identity(target)
    revision(expected_rev,1)
    with bridge.atomic():
        state=_snapshot(bridge,mapping,review)
        if state["state"]!="current":
            raise ContractError("workflow not current: "+state["state"])
        row=bridge.latest(target)
        deps={v["artifact"]:v["revision"] for v in state["artifacts"].values()}
        if (row is None or row["kind"]!="workflow-review" or row["rev"]!=expected_rev
                or row["digest"]!=expected_digest or json.loads(row["inputs"])!=deps):
            raise ContractError("missing, unapproved or stale workflow review")
        data=bridge.read(target,expected_rev)
        canonical=encode({"schema":1,"scope":"joint fixture lineage review; no release approval",
                          "artifacts":state["artifacts"]}).encode("ascii")
        if data!=canonical:
            raise ContractError("workflow review content mismatch")
        return data
