import unittest
from estudio.core import ContractError
from estudio.assembly import validate_outputs,make_bundle,validate_bundle

BOARD=b'(kicad_pcb (footprint "L:R" (layer "F.Cu") (at 20 15 -90) (attr smd) (fp_text reference "R1") (fp_text value "1k") (pad "1" smd rect (net 1 "A"))))'
XML=b'<export><components><comp ref="R1"><value>1k</value><footprint>L:R</footprint></comp></components><nets><net name="A"><node ref="R1" pin="1"/></net></nets></export>'
BOM=b'Refs,Value,Footprint,Qty\nR1,1k,L:R,1\n'
POS=b'Ref,Val,Package,PosX,PosY,Rot,Side\nR1,1k,R,20,-15,270,top\n'

class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.files={"bom.csv":BOM,"placement.csv":POS,"netlist.xml":XML}
        self.snap={"board":BOARD,"schematic":b"fixture","project":b"{}"}
        self.refs={k:[k,1,"fixture"] for k in self.snap}

    def test_valid_inventory(self):
        self.assertEqual(validate_outputs(self.files,BOARD)["placed_components"],1)
        raw,meta=make_bundle(self.files,self.snap,self.refs)
        self.assertEqual(validate_bundle(raw,self.snap,self.refs),meta)

    def test_wrong_bom(self):
        for data in (BOM.replace(b",1\n",b",2\n"),BOM.replace(b"1k",b"2k"),BOM+BOM.splitlines()[1]+b"\n"):
            with self.assertRaises(ContractError):
                validate_outputs(dict(self.files,**{"bom.csv":data}),BOARD)

    def test_wrong_placement(self):
        for old,new in ((b"-15",b"15"),(b"270",b"90"),(b"top",b"bottom"),(b"20",b"nan")):
            with self.assertRaises(ContractError):
                validate_outputs(dict(self.files,**{"placement.csv":POS.replace(old,new)}),BOARD)

    def test_stale_source_and_wrong_net(self):
        raw,_=make_bundle(self.files,self.snap,self.refs)
        with self.assertRaises(ContractError):
            validate_bundle(raw,dict(self.snap,project=b'{"changed":true}'),self.refs)
        with self.assertRaises(ContractError):
            validate_outputs(dict(self.files,**{"netlist.xml":XML.replace(b'pin="1"',b'pin="2"')}),BOARD)
