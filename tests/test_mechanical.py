import struct
import unittest
from estudio.core import ContractError
from estudio.mechanical import BoxReview,mesh_oracle,triangles

def cube():
    v=[(0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1)]
    quads=[(0,3,2,1),(4,5,6,7),(0,1,5,4),(3,7,6,2),(0,4,7,3),(1,2,6,5)]
    faces=[]
    for a,b,c,d in quads:
        faces.extend(((v[a],v[b],v[c]),(v[a],v[c],v[d])))
    return faces

def stl(faces):
    return bytes(80)+struct.pack("<I",len(faces))+b"".join(
        struct.pack("<12fH",0,0,0,*(n for v in f for n in v),0) for f in faces)

class MechanicalTests(unittest.TestCase):
    def test_box(self):
        result=mesh_oracle(stl(cube()),BoxReview(1,1,1))
        self.assertEqual(result["triangles"],12)
        self.assertAlmostEqual(result["volume_mm3"],1)

    def test_open_and_reversed(self):
        faces=cube()
        for wrong in (faces[:-1],[tuple(reversed(faces[0]))]+faces[1:],faces+[faces[0]]):
            with self.assertRaises(ContractError):
                mesh_oracle(stl(wrong),BoxReview(1,1,1))

    def test_wrong_dimensions_and_truncated_mesh(self):
        with self.assertRaises(ContractError):
            mesh_oracle(stl(cube()),BoxReview(2,1,1))
        with self.assertRaises(ContractError):
            triangles(stl(cube())[:-1])

    def test_invalid_review(self):
        for args in ((True,1,1),(0,1,1),(201,1,1)):
            with self.assertRaises(ContractError):
                BoxReview(*args)
