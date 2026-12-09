import unittest
from estudio.core import ContractError
from estudio.fabrication import LAYERS, drill, expected_holes, make_bundle, validate_bundle, gerber

BOARD=b'(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal)) (via (at 20 15) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu")))'
DRILL=b'M48\nFMAT,2\nMETRIC\nT1C0.400\n%\nG90\nG05\nT1\nX20.0Y-15.0\nM30\n'
def plot(layer):
    return ("%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,"+LAYERS[layer]+"*%\nX20000000Y-15000000D03*\nM02*\n").encode()

class FabricationTests(unittest.TestCase):
    def setUp(self):
        self.files={layer+".gbr":plot(layer) for layer in LAYERS}
        self.files["holes.drl"]=DRILL
        self.refs={"board":["board",1,"fixture"],"project":["project",1,"fixture"]}

    def test_drill_oracle(self):
        self.assertEqual(drill(DRILL),expected_holes(BOARD))
        for raw in (DRILL.replace(b"METRIC",b"INCH"),DRILL.replace(b"T1\n",b"T2\n"),DRILL[:-4]):
            with self.subTest(raw=raw),self.assertRaises(ContractError):
                drill(raw)

    def test_gerber_identity(self):
        with self.assertRaises(ContractError):
            gerber(plot("F.Cu"),"B.Cu")
        with self.assertRaises(ContractError):
            gerber(plot("F.Cu").replace(b"D03*",b"D02*"),"F.Cu")

    def test_package_roundtrip(self):
        data,meta=make_bundle(self.files,BOARD,b"{}",self.refs)
        self.assertEqual(validate_bundle(data,BOARD,b"{}",self.refs),meta)
        self.assertEqual(meta["drill_hits"],1)
        with self.assertRaises(ContractError):
            validate_bundle(data,BOARD,b'{"changed":true}',self.refs)

    def test_wrong_drill_and_inventory(self):
        for files in (dict(self.files,**{"holes.drl":DRILL.replace(b"X20.0",b"X21.0")}),
                      dict(self.files,**{"extra":b"x"})):
            with self.assertRaises(ContractError):
                make_bundle(files,BOARD,b"{}",self.refs)
