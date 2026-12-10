"""Synthetic contract fixtures; native engine results are a separate CI job."""
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
import zipfile
from estudio.bridge import Bridge,KINDS,digest,encode
from estudio.core import ContractError
from estudio import assembly,fabrication,mechanical,firmware_bundle,manufacturing
from estudio.firmware import AVRFixture,CONFIG
from estudio.electrical import parse_report,compare_pins

BOARD=b'(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal)) (via (at 20 15) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu")) (footprint "L:R" (layer "F.Cu") (at 20 15 -90) (attr smd) (fp_text reference "R1") (fp_text value "1k") (pad "1" smd rect (net 1 "A"))))'
XML=b'<export><components><comp ref="R1"><value>1k</value><footprint>L:R</footprint></comp></components><nets><net name="A"><node ref="R1" pin="1"/></net></nets></export>'
STEP=b"ISO-10303-21;\nEND-ISO-10303-21;\n"

def stl():
    v=[(0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1)]
    quads=[(0,3,2,1),(4,5,6,7),(0,1,5,4),(3,7,6,2),(0,4,7,3),(1,2,6,5)]
    faces=[]
    for a,b,c,d in quads:
        faces.extend(((v[a],v[b],v[c]),(v[a],v[c],v[d])))
    return bytes(80)+struct.pack("<I",len(faces))+b"".join(
        struct.pack("<12fH",0,0,0,*(n for p in f for n in p),0) for f in faces)

def record(address,kind,data=b""):
    b=bytes([len(data)])+address.to_bytes(2,"big")+bytes([kind])+data
    return b":"+(b+bytes([-sum(b)%256])).hex().upper().encode()+b"\n"

class ManufacturingTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.b=Bridge(self.root/"project.sqlite")
        self.addCleanup(self.b.close)
        self.box=mechanical.BoxReview(1,1,1)
        self.fw=AVRFixture(1)
        self.refs={}
        self.sources={"board":BOARD,"schematic":b"(kicad_sch)","project":b"{}",
                      "model":b"synthetic FCStd bytes","source":self.fw.source()}
        self.put("design",manufacturing.design_plan(self.sources,self.box,self.fw))
        for k,v in self.sources.items():
            self.put(k,v)
        image=bytes(range(32))+self.fw.marker
        hexdata=record(0,0,image)+record(0,1)
        elf=b"\x7fELF\x01\x01\x01"+bytes(9)+struct.pack("<HHI",2,83,1)+bytes(28)+image
        self.put("hex",hexdata)
        fab={k+".gbr":("%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,"+v+
                         "*%\nX20000000Y-15000000D03*\nM02*\n").encode() for k,v in fabrication.LAYERS.items()}
        fab["holes.drl"]=b"M48\nFMAT,2\nMETRIC\nT1C0.400\n%\nG90\nG05\nT1\nX20.0Y-15.0\nM30\n"
        raw,_=fabrication.make_bundle(fab,BOARD,b"{}",{k:list(self.refs[k]) for k in ("board","project")})
        self.put("fabrication",raw)
        asm={"bom.csv":b"Refs,Value,Footprint,Qty\nR1,1k,L:R,1\n",
             "placement.csv":b"Ref,Val,Package,PosX,PosY,Rot,Side\nR1,1k,R,20,-15,270,top\n",
             "netlist.xml":XML}
        roles=("board","schematic","project")
        raw,_=assembly.make_bundle(asm,{k:self.sources[k] for k in roles},{k:self.refs[k] for k in roles})
        self.put("assembly",raw)
        mesh=stl()
        geom={"valid":True,"solids":1,"bounds_mm":[0,1,0,1,0,1],"volume_mm3":1}
        proof={"ok":True,"source":geom,"step":geom,"source_sha256":digest(self.sources["model"]),
               "step_sha256":digest(STEP),"stl_sha256":digest(mesh)}
        raw,_=mechanical.make_bundle({"part.step":STEP,"part.stl":mesh,"geometry.json":encode(proof).encode()},
                                     self.sources["model"],self.refs["model"],self.box)
        self.put("mechanical",raw)
        self.put("firmware",firmware_bundle.create_bundle({"main.c":self.fw.source(),
                 "platformio.ini":CONFIG.encode(),"firmware.hex":hexdata,"firmware.elf":elf,"flash.bin":image},
                 "source",1,"hex",1,self.fw))
        erc={"$schema":"https://schemas.kicad.org/erc.v1.json","source":"review.kicad_sch",
             "kicad_version":"10.0.8","coordinate_units":"mm","sheets":[{"violations":[{"severity":"error","type":"test"}]}]}
        drc={"$schema":"https://schemas.kicad.org/drc.v1.json","source":"review.kicad_pcb",
             "kicad_version":"10.0.8","coordinate_units":"mm","violations":[],"unconnected_items":[],"schematic_parity":[]}
        native={"erc.json":encode(erc),"drc.json":encode(drc),"netlist.xml":XML.decode()}
        result={"schema":1,"inputs":{k:{"id":self.refs[k][0],"revision":1,"sha256":self.refs[k][2]} for k in roles},
                "erc":parse_report(native["erc.json"].encode(),"erc","review.kicad_sch",5),
                "drc":parse_report(native["drc.json"].encode(),"drc","review.kicad_pcb",0),
                "connectivity":compare_pins(XML,BOARD),"blocked":True,"native":native,
                "native_sha256":{k:digest(v.encode()) for k,v in native.items()}}
        self.put("electrical",encode(result).encode())

    def put(self,role,data):
        kind,deps=manufacturing.GRAPH[role]
        r=self.b.stage(role,kind,KINDS[kind],data,expected=0,inputs={k:1 for k in deps})
        self.b.approve(r.tx,r.approval)
        self.refs[role]=(role,1,r.digest)

    def stage(self):
        return manufacturing.stage_candidate(self.b,self.refs,"candidate",0,box=self.box,fw=self.fw)

    def test_approved_exact_package(self):
        r,meta=self.stage()
        self.assertFalse(meta["manufacturing_authorized"])
        self.assertTrue(meta["summary"]["electrical"]["blocked"])
        def export(name):
            return manufacturing.export_candidate(self.b,self.root,name,self.refs,"candidate",1,r.digest,
                                                  box=self.box,fw=self.fw)
        with self.assertRaises(ContractError):
            export("out.zip")
        self.b.approve(r.tx,r.approval)
        export("out.zip")
        export("out.zip")
        with zipfile.ZipFile(self.root/"out.zip") as z:
            self.assertEqual(set(z.namelist()),set(manufacturing.PATHS.values())|{"manifest.json"})
            self.assertEqual(json.loads(z.read("manifest.json")),meta)
            self.assertEqual(z.read("fabrication.zip"),self.b.read("fabrication",1))

    def test_wrong_role_and_wrong_plan(self):
        with self.assertRaises(ContractError):
            manufacturing.stage_candidate(self.b,dict(self.refs,board=self.refs["model"]),"candidate",0,box=self.box,fw=self.fw)
        with self.assertRaises(ContractError):
            manufacturing.stage_candidate(self.b,self.refs,"candidate",0,box=mechanical.BoxReview(2,1,1),fw=self.fw)

    def test_wrong_nested_payload(self):
        old=self.refs["fabrication"]
        r=self.b.stage("fabrication","fabrication-bundle","estudio",b"not a ZIP",expected=1,inputs={"board":1,"project":1})
        self.b.approve(r.tx,r.approval)
        self.refs["fabrication"]=(old[0],2,r.digest)
        with self.assertRaises(ContractError):
            self.stage()

    def test_stale_approval_and_export(self):
        r,_=self.stage()
        changed=self.b.stage("design","design-review","estudio",b"new plan",expected=1)
        self.b.approve(changed.tx,changed.approval)
        with self.assertRaises(ContractError):
            self.b.approve(r.tx,r.approval)
        with self.assertRaises(ContractError):
            self.stage()


    def test_readiness_requires_approved_exact_candidate(self):
        from estudio import readiness
        r,_=self.stage()
        candidate=("candidate",1,r.digest)
        with self.assertRaises(ContractError):
            readiness.stage_report(self.b,self.refs,candidate,{},"review",0,box=self.box,fw=self.fw)
        self.b.approve(r.tx,r.approval)
        report,meta=readiness.stage_report(self.b,self.refs,candidate,{},"review",0,box=self.box,fw=self.fw)
        self.assertEqual(meta["gates"]["package_integrity"]["status"],"pass")
        self.assertEqual(meta["gates"]["electrical_rules"]["status"],"blocked")
        self.assertEqual(set(meta["blockers"]),set(readiness.REQUIRED)|{"electrical_rules"})
        self.assertFalse(meta["manufacturing_authorized"])
        ref=("review",1,report.digest)
        def export():
            return readiness.export_report(self.b,self.root,"review.json",self.refs,candidate,{},ref,
                                           box=self.box,fw=self.fw)
        with self.assertRaises(ContractError):
            export()
        self.b.approve(report.tx,report.approval)
        export()
        export()
        self.assertEqual(json.loads((self.root/"review.json").read_bytes()),meta)

    def test_readiness_submissions_never_clear_external_gates(self):
        from estudio import readiness
        r,_=self.stage()
        self.b.approve(r.tx,r.approval)
        candidate=("candidate",1,r.digest)
        evidence={}
        for gate in readiness.REQUIRED:
            e=readiness.submit_evidence(self.b,self.refs,candidate,"e-"+gate,0,box=self.box,fw=self.fw,
                                        gate=gate,reviewer="claimed-reviewer",payload=b'{"pass":true}')
            with self.assertRaises(ContractError):
                readiness.stage_report(self.b,self.refs,candidate,{gate:(e.artifact,1,e.digest)},
                                       "review",0,box=self.box,fw=self.fw)
            self.b.approve(e.tx,e.approval)
            evidence[gate]=(e.artifact,1,e.digest)
        r,meta=readiness.stage_report(self.b,self.refs,candidate,evidence,"review",0,box=self.box,fw=self.fw)
        self.b.approve(r.tx,r.approval)
        self.assertTrue(all(meta["gates"][gate]["status"]=="submitted-unverified" for gate in evidence))
        self.assertEqual(meta["state"],"blocked")
        self.assertFalse(meta["manufacturing_authorized"])

    def test_readiness_rejects_wrong_gate_and_changed_evidence(self):
        from estudio import readiness
        r,_=self.stage()
        self.b.approve(r.tx,r.approval)
        candidate=("candidate",1,r.digest)
        def submit(expected,payload):
            return readiness.submit_evidence(self.b,self.refs,candidate,"evidence",expected,
                                             box=self.box,fw=self.fw,gate="cam_geometry",
                                             reviewer="reviewer",payload=payload)
        e=submit(0,b"first")
        self.b.approve(e.tx,e.approval)
        evidence={"cam_geometry":("evidence",1,e.digest)}
        with self.assertRaises(ContractError):
            readiness.stage_report(self.b,self.refs,candidate,{"mechanical_fit":evidence["cam_geometry"]},
                                   "review",0,box=self.box,fw=self.fw)
        r,_=readiness.stage_report(self.b,self.refs,candidate,evidence,"review",0,box=self.box,fw=self.fw)
        changed=submit(1,b"second")
        self.b.approve(changed.tx,changed.approval)
        with self.assertRaises(ContractError):
            self.b.approve(r.tx,r.approval)

    def test_readiness_stale_plan_blocks_export(self):
        from estudio import readiness
        r,_=self.stage()
        self.b.approve(r.tx,r.approval)
        candidate=("candidate",1,r.digest)
        report,_=readiness.stage_report(self.b,self.refs,candidate,{},"review",0,box=self.box,fw=self.fw)
        self.b.approve(report.tx,report.approval)
        changed=self.b.stage("design","design-review","estudio",b"changed plan",expected=1)
        self.b.approve(changed.tx,changed.approval)
        with self.assertRaises(ContractError):
            readiness.export_report(self.b,self.root,"stale.json",self.refs,candidate,{},
                                    ("review",1,report.digest),box=self.box,fw=self.fw)
        self.assertFalse((self.root/"stale.json").exists())

    def test_readiness_rejects_tampered_evidence(self):
        from estudio import readiness
        r,_=self.stage()
        self.b.approve(r.tx,r.approval)
        candidate=("candidate",1,r.digest)
        raw=readiness.evidence_bytes(candidate,"cam_geometry","reviewer",b"data")
        obj=json.loads(raw)
        obj["verification"]="verified"
        e=self.b.stage("fake","manufacturing-evidence","estudio",encode(obj).encode(),
                       expected=0,inputs={"candidate":1})
        self.b.approve(e.tx,e.approval)
        with self.assertRaises(ContractError):
            readiness.stage_report(self.b,self.refs,candidate,{"cam_geometry":("fake",1,e.digest)},
                                   "review",0,box=self.box,fw=self.fw)
