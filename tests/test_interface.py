import unittest
from estudio.core import ContractError
from estudio.interface import derive,verify_gpio
from scripts.e5f2_fixture import pcb

XML=b'''<export><components><comp ref="J1"><value>D13_GND</value></comp><comp ref="J2"><value>SENSE_GND</value></comp><comp ref="R1"><value>1000</value></comp><comp ref="C1"><value>1000n</value></comp></components><nets><net name="drive"><node ref="J1" pin="1"/><node ref="R1" pin="1"/></net><net name="sense"><node ref="R1" pin="2"/><node ref="C1" pin="1"/><node ref="J2" pin="1"/></net><net name="return"><node ref="J1" pin="2"/><node ref="C1" pin="2"/><node ref="J2" pin="2"/></net></nets></export>'''

class InterfaceTests(unittest.TestCase):
    def test_derived_values(self):
        meta,rc,fw=derive(XML,pcb(),1)
        self.assertEqual(meta["gpio"],"PB5")
        self.assertAlmostEqual(rc.tau,0.001)
        self.assertIn(b"PORTB |= _BV(PORTB5)",fw.source())

    def test_wrong_values_and_topology(self):
        for raw in (XML.replace(b"<value>1000</value>",b"<value>2000</value>"),
                    XML.replace(b'pin="1"',b'pin="9"',1)):
            with self.assertRaises(ContractError):
                derive(raw,pcb(),1)
        with self.assertRaises(ContractError):
            derive(XML,pcb().replace(b'(net 1 "/DRIVE")',b'(net 2 "/SENSE")',1+1),1)

    def test_compiled_gpio_gate(self):
        dis="00000080 <main>:\n  80: 25 9a sbi 0x04, 5\n  82: 2d 9a sbi 0x05, 5\n"
        self.assertTrue(verify_gpio(dis))
        with self.assertRaises(ContractError):
            verify_gpio(dis.replace("0x05, 5","0x05, 4"))
