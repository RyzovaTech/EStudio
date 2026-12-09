import unittest
from estudio.simulation import Divider, validate_raw
from estudio.core import ContractError


def raw(mid="5.0",current="-0.005",flags="real",points="1"):
    return (f"Title: Estudio DC divider\nPlotname: Operating Point\nFlags: {flags}\n"
            f"No. Variables: 3\nNo. Points: {points}\nVariables:\n"
            "0 v(in) voltage\n1 v(mid) voltage\n2 i(v1) current\n"
            f"Values:\n0 10.0\n {mid}\n {current}\n").encode()


class SimulationTests(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(validate_raw(raw(),Divider(10,1000,1000))["v(mid)"],5)

    def test_wrong_nonfinite_values(self):
        for value in ("4.9","nan","inf","-inf"):
            with self.subTest(value=value),self.assertRaises(ContractError):
                validate_raw(raw(mid=value),Divider(10,1000,1000))

    def test_bad_current_and_shape(self):
        for data in (raw(current="0.005"),raw(flags="complex"),raw(points="2"),
                     raw().replace(b"i(v1)",b"v(mid)"),raw().replace(b"voltage",b"current")):
            with self.subTest(data=data),self.assertRaises(ContractError):
                validate_raw(data,Divider(10,1000,1000))

    def test_parameter_bounds(self):
        for args in ((True,1000,1000),(float("nan"),1000,1000),(10,0,1000),(10,1000,1e8)):
            with self.subTest(args=args),self.assertRaises(ContractError):
                Divider(*args)

    def test_canonical_deck(self):
        d=Divider(10,1000,3000)
        self.assertEqual(d.expected()["v(mid)"],7.5)
        self.assertIn(b"R2 mid 0 3000\n",d.deck())
        self.assertNotIn(b"shell",d.deck())
