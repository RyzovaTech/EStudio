"""E6D: unified, explicitly non-authorizing manufacturing candidate.

All nested bundles are revalidated against one approved source plan. A shared
plan is lineage evidence, not proof that the domains are physically compatible.
Trusted local coordinator/native tools; no manufacturing or flashing action.
"""
import io
import json
import zipfile
from .bridge import MAX_BYTES, digest, encode, identity, revision
from .core import ContractError
from . import fabrication, assembly, mechanical, firmware_bundle
from .firmware import AVRFixture
from .electrical import parse_report, compare_pins, schematic_pins, groups
from .transfer import TransferRoot

GRAPH={
    "design":("design-review",()),
    "board":("pcb",("design",)),
    "schematic":("schematic",("design",)),
    "project":("kicad-project",("design",)),
    "model":("enclosure",("design",)),
    "source":("firmware-source",("design",)),
    "hex":("firmware-hex",("source",)),
    "fabrication":("fabrication-bundle",("board","project")),
    "assembly":("assembly-bundle",("board","schematic","project")),
    "mechanical":("mechanical-bundle",("model",)),
    "firmware":("firmware-bundle",("hex",)),
    "electrical":("electrical-report",("board","schematic","project")),
}
SOURCES=("board","schematic","project","model","source")
PATHS={"design":"design.json","board":"sources/board.kicad_pcb",
       "schematic":"sources/board.kicad_sch","project":"sources/board.kicad_pro",
       "model":"sources/part.FCStd","source":"sources/main.c","hex":"sources/firmware.hex",
       "fabrication":"fabrication.zip","assembly":"assembly.zip",
       "mechanical":"mechanical.zip","firmware":"firmware.zip",
       "electrical":"electrical.json"}
SCOPE="unified manufacturing candidate; NOT approved for manufacture"


def design_plan(sources,box,fw):
    if (set(sources)!=set(SOURCES) or type(box) is not mechanical.BoxReview or type(fw) is not AVRFixture
            or any(not isinstance(v,bytes) or not 0<len(v)<=MAX_BYTES for v in sources.values())
            or sources["source"]!=fw.source()):
        raise ContractError("invalid bounded manufacturing source plan")
    return encode({"schema":1,"scope":SCOPE,"source_sha256":{k:digest(v) for k,v in sources.items()},
                   "dimensions_mm":list(box.dimensions),"firmware_fixture":fw.number,
                   "physical_compatibility_verified":False}).encode()


def normalized(refs):
    if not isinstance(refs,dict) or set(refs)!=set(GRAPH):
        raise ContractError("exact manufacturing roles required")
    result={}
    for role,ref in refs.items():
        if not isinstance(ref,(list,tuple)) or len(ref)!=3:
            raise ContractError("invalid artifact reference")
        key,rev,sha=ref
        identity(key)
        revision(rev,1)
        if not isinstance(sha,str) or len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha):
            raise ContractError("invalid SHA-256 reference")
        result[role]=(key,rev,sha)
    if len({v[0] for v in result.values()})!=len(result):
        raise ContractError("distinct manufacturing identities required")
    return result


def snapshot(b,refs):
    data={}
    for role,(kind,parents) in GRAPH.items():
        key,rev,sha=refs[role]
        row=b.latest(key)
        deps={refs[p][0]:refs[p][1] for p in parents}
        if (row is None or row["kind"]!=kind or row["rev"]!=rev
                or row["digest"]!=sha or json.loads(row["inputs"])!=deps):
            raise ContractError("wrong or stale manufacturing lineage: "+role)
        b.dependencies(key,kind,rev,deps)
        data[role]=b.read(key,rev)
    return data


def electrical_review(raw,board,refs,assembly_xml):
    try:
        obj=json.loads(raw)
        want={role:{"id":refs[role][0],"revision":refs[role][1],"sha256":refs[role][2]}
              for role in ("board","schematic","project")}
        if obj["schema"]!=1 or obj["inputs"]!=want:
            raise ValueError("electrical report source mismatch")
        native={k:v.encode("utf-8") for k,v in obj["native"].items()}
        if set(native)!={"erc.json","drc.json","netlist.xml"}:
            raise ValueError("wrong native evidence inventory")
        if obj["native_sha256"]!={k:digest(v) for k,v in native.items()}:
            raise ValueError("native evidence hash mismatch")
        erc=parse_report(native["erc.json"],"erc","review.kicad_sch",5 if obj["erc"]["blocked"] else 0)
        drc=parse_report(native["drc.json"],"drc","review.kicad_pcb",5 if obj["drc"]["blocked"] else 0)
        pins=compare_pins(native["netlist.xml"],board)
        blocked=erc["blocked"] or drc["blocked"] or not pins["match"]
        if (erc!=obj["erc"] or drc!=obj["drc"] or pins!=obj["connectivity"]
                or obj["blocked"] is not blocked
                or assembly.xml_inventory(native["netlist.xml"])!=assembly.xml_inventory(assembly_xml)
                or groups(schematic_pins(native["netlist.xml"]))!=groups(schematic_pins(assembly_xml))):
            raise ValueError("electrical/assembly evidence mismatch")
        return {"blocked":blocked,"erc":erc,"drc":drc,"connectivity":pins}
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise ContractError("invalid electrical evidence: "+str(exc)) from exc


def package(data,refs,box,fw):
    sources={k:data[k] for k in SOURCES}
    if data["design"]!=design_plan(sources,box,fw):
        raise ContractError("source bytes differ from approved manufacturing plan")
    fab_refs={k:list(refs[k]) for k in ("board","project")}
    asm_refs={k:refs[k] for k in ("board","schematic","project")}
    asm_sources={k:data[k] for k in asm_refs}
    fab=fabrication.validate_bundle(data["fabrication"],data["board"],data["project"],fab_refs)
    assy=assembly.validate_bundle(data["assembly"],asm_sources,asm_refs)
    mech=mechanical.validate_bundle(data["mechanical"],data["model"],refs["model"],box)
    fw_files,firm=firmware_bundle.validate_bundle(data["firmware"],refs["source"][0],refs["source"][1],
                                                 refs["hex"][0],refs["hex"][1],fw)
    if fw_files["main.c"]!=data["source"] or fw_files["firmware.hex"]!=data["hex"]:
        raise ContractError("firmware bundle differs from approved source/HEX")
    # The nested archive has already passed strict inventory/size validation.
    with zipfile.ZipFile(io.BytesIO(data["assembly"])) as z:
        electrical=electrical_review(data["electrical"],data["board"],refs,z.read("netlist.xml"))
    blockers=["physical cross-domain compatibility unverified","production manufacturing qualification pending"]
    if electrical["blocked"]:
        blockers.append("electrical rule or connectivity findings")
    meta={"schema":1,"scope":SCOPE,"manufacturing_authorized":False,
          "blockers":blockers,"roles":{k:{"artifact":v[0],"revision":v[1],"sha256":v[2],
                    "kind":GRAPH[k][0],"path":PATHS[k]} for k,v in refs.items()},
          "members":{PATHS[k]:{"bytes":len(v),"sha256":digest(v)} for k,v in data.items()},
          "summary":{"drill_hits":fab["drill_hits"],"assembly":assy["validation"],
                     "mesh":mech["mesh"],"firmware_target":firm["target"],"electrical":electrical}}
    # Reject oversized combined material before allocating the ZIP.
    manifest=encode(meta).encode()
    if sum(map(len,data.values()))+len(manifest)+8192>MAX_BYTES:
        raise ContractError("unified package exceeds bridge size bound")
    out=io.BytesIO()
    files={PATHS[k]:v for k,v in data.items()}
    files["manifest.json"]=manifest
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name,raw in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,raw)
    return out.getvalue(),meta


def stage_candidate(b,refs,target,expected,*,box,fw):
    refs=normalized(refs)
    identity(target)
    revision(expected)
    deps={v[0]:v[1] for v in refs.values()}
    if target in deps:
        raise ContractError("candidate must use distinct identity")
    with b.atomic():
        data=snapshot(b,refs)
        b.dependencies(target,"manufacturing-bundle",expected,deps)
        raw,meta=package(data,refs,box,fw)
    return b.stage(target,"manufacturing-bundle","estudio",raw,expected=expected,inputs=deps),meta


def export_candidate(b,root,name,refs,target,rev,sha,*,box,fw):
    refs=normalized(refs)
    identity(target)
    revision(rev,1)
    deps={v[0]:v[1] for v in refs.values()}
    with b.atomic():
        data=snapshot(b,refs)
        row=b.latest(target)
        if (row is None or row["kind"]!="manufacturing-bundle" or row["rev"]!=rev
                or row["digest"]!=sha or json.loads(row["inputs"])!=deps):
            raise ContractError("not an approved current unified candidate")
        b.dependencies(target,"manufacturing-bundle",rev,deps)
        canonical,_=package(data,refs,box,fw)
        if b.read(target,rev)!=canonical:
            raise ContractError("unified package differs from validated current inputs")
        with TransferRoot(root) as files:
            return files.export(b,target,rev,name,expected_digest=sha)
