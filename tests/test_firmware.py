import struct
import unittest
from estudio.core import ContractError
from estudio.firmware import AVRFixture, decode_hex, validate_firmware


def record(address,kind,payload=b""):
    b=bytes([len(payload)])+address.to_bytes(2,"big")+bytes([kind])+payload
    return b":"+ (b+bytes([-sum(b)%256])).hex().upper().encode()+b"\n"


class FirmwareTests(unittest.TestCase):
    def setUp(self):
        self.review=AVRFixture(1)
        self.image=bytes(range(32))+self.review.marker
        self.hex=record(0,0,self.image)+record(0,1)
        self.elf=b"\x7fELF\x01\x01\x01"+bytes(9)+struct.pack("<HHI",2,83,1)+bytes(28)+self.image

    def test_valid_image(self):
        self.assertEqual(validate_firmware(self.hex,self.elf,self.image,self.review),self.image)

    def test_malformed_records(self):
        for data in (self.hex[:-12],self.hex+b"\n"+record(0,1),
                     record(0,0,self.image)+record(0,0,b"x")+record(0,1),
                     record(32256,0,self.image)+record(0,1),
                     self.hex.replace(b":00000001FF",b":00000001FE")):
            with self.subTest(data=data),self.assertRaises(ContractError):
                decode_hex(data)

    def test_wrong_identity_and_binary(self):
        for elf,image,review in ((self.elf[:18]+b"\x3e\x00"+self.elf[20:],self.image,self.review),
                                 (self.elf,self.image+b"x",self.review),
                                 (self.elf,self.image,AVRFixture(2))):
            with self.subTest(review=review),self.assertRaises(ContractError):
                validate_firmware(self.hex,elf,image,review)

    def test_bounds(self):
        for n in (True,0,1000000,"1"):
            with self.subTest(n=n),self.assertRaises(ContractError):
                AVRFixture(n)
        self.assertNotEqual(AVRFixture(1).source(),AVRFixture(2).source())
