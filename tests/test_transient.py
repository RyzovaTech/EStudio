import math
import unittest
from estudio.core import ContractError
from estudio.transient import RCTransient, validate_transient_raw, waveform_svg


def fixture(review):
    rows=[]
    for i in range(501):
        t=review.stop*i/500
        rows.append(f"{i} {t:.15g}\n {review.expected(t):.15g}\n")
    return ("Title: Test fixture (not native evidence)\nPlotname: Transient Analysis\n"
            "Flags: real\nNo. Variables: 2\nNo. Points: 501\nVariables:\n"
            "0 time time\n1 v(out) voltage\nValues:\n"+"".join(rows)).encode()


class RCTransientTests(unittest.TestCase):
    def setUp(self):
        self.review=RCTransient(10,1000,1e-6)
        self.raw=fixture(self.review)

    def test_reference_and_svg(self):
        points=validate_transient_raw(self.raw,self.review)
        self.assertEqual(len(points),501)
        self.assertAlmostEqual(points[100][1],10*(1-math.exp(-1)))
        self.assertIn("<polyline",waveform_svg(self.raw,self.review))

    def test_bad_samples(self):
        for data in (self.raw.replace(b"0 0\n 0\n",b"0 0\n nan\n"),
                     self.raw.replace(b"0 0\n 0\n",b"0 0\n 5\n"),
                     self.raw.replace(b"1 1e-05",b"1 0"),
                     self.raw.replace(b"1 v(out) voltage",b"1 v(out) current"),
                     self.raw[:-40],self.raw.replace(b"Flags: real",b"Flags: complex")):
            with self.subTest(data=data[:120]),self.assertRaises(ContractError):
                validate_transient_raw(data,self.review)

    def test_wrong_circuit(self):
        with self.assertRaises(ContractError):
            validate_transient_raw(self.raw,RCTransient(10,2000,1e-6))

    def test_parameter_bounds(self):
        for args in ((True,1000,1e-6),(10,0,1e-6),(10,1000,float("nan")),(10,100,1e-9)):
            with self.subTest(args=args),self.assertRaises(ContractError):
                RCTransient(*args)
