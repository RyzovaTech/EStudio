import json
import unittest
from estudio.core import ContractError
from estudio.electrical import compare_pins, parse_report, schematic_pins

XML=b'<export><nets><net name="A"><node ref="J1" pin="1"/><node ref="R1" pin="1"/></net><net name="B"><node ref="R1" pin="2"/></net></nets></export>'
PCB=b'(kicad_pcb (footprint "X" (fp_text reference "J1") (pad "1" smd rect (net 1 "A"))) (footprint "Y" (property "Reference" "R1") (pad "1" smd rect (net 1 "A")) (pad "2" smd rect (net 2 "B"))))'


class ElectricalTests(unittest.TestCase):
    def test_partition(self):
        self.assertTrue(compare_pins(XML,PCB)["match"])
        self.assertTrue(compare_pins(XML,PCB.replace(b'"A"',b'"C"'))["match"])
        self.assertFalse(compare_pins(XML,PCB.replace(b'(net 2 "B")',b'(net 1 "A")'))["match"])

    def test_invalid_documents(self):
        for xml in (b"<export/>",XML.replace(b'</net></nets>',b'<node ref="J1" pin="1"/></net></nets>'),
                    b'<!DOCTYPE export><export/>'):
            with self.subTest(xml=xml),self.assertRaises(ContractError):
                schematic_pins(xml)
        with self.assertRaises(ContractError):
            compare_pins(XML,PCB[:-1])

    def test_native_report_exit_gate(self):
        data={"$schema":"https://schemas.kicad.org/erc.v1.json","source":"review.kicad_sch",
              "kicad_version":"10.0.8","coordinate_units":"mm",
              "sheets":[{"violations":[{"severity":"error","type":"power_pin_not_driven"}]}]}
        raw=json.dumps(data).encode()
        self.assertTrue(parse_report(raw,"erc","review.kicad_sch",5)["blocked"])
        with self.assertRaises(ContractError):
            parse_report(raw,"erc","review.kicad_sch",0)
        data["sheets"][0]["violations"]=[]
        self.assertFalse(parse_report(json.dumps(data).encode(),"erc","review.kicad_sch",0)["blocked"])

    def test_drc_requires_parity(self):
        data={"$schema":"https://schemas.kicad.org/drc.v1.json","source":"review.kicad_pcb",
              "kicad_version":"10.0.8","coordinate_units":"mm","violations":[],"unconnected_items":[]}
        with self.assertRaises(ContractError):
            parse_report(json.dumps(data).encode(),"drc","review.kicad_pcb",0)
        data["schematic_parity"]=[]
        self.assertEqual(parse_report(json.dumps(data).encode(),"drc","review.kicad_pcb",0)["parity"],0)
