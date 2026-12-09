"""Qualify two actual vendored PlatformIO builds for AVR, without flashing."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.firmware import AVRFixture, NativeFirmware


def need(value,message):
    if not value:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--pio",type=Path,required=True)
    p.add_argument("--core-dir",type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    native=NativeFirmware(a.root,a.pio,a.core_dir)
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        for rev in (1,2):
            review=AVRFixture(rev)
            src=b.stage("source","firmware-source","estudio",review.source(),expected=rev-1)
            need(b.approve(src.tx,src.approval)==rev,"source revision")
            if rev==2:
                try:
                    b.stage("stale","firmware-hex","platformio",b.read("firmware",1),expected=0,inputs={"source":1})
                except ContractError as exc:
                    need("stale input" in str(exc),"unexpected rejection")
                else:
                    raise RuntimeError("stale firmware accepted")
            receipt,proof,job=native.stage(b,"source",rev,src.digest,"firmware",rev-1,review=review)
            old=b.latest("firmware")
            need((old["rev"] if old else 0)==rev-1,"published before approval")
            need(b.approve(receipt.tx,receipt.approval)==rev,"firmware revision")
            need(b.read("firmware",rev)==(job/".pio/build/uno/firmware.hex").read_bytes(),"native byte mismatch")
            evidence.append(dict(proof,revision=rev,source_sha256=src.digest,
                                 hex_sha256=receipt.digest,job=job.name))
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
        need(evidence[0]["flash_sha256"]!=evidence[1]["flash_sha256"],"unchanged native image")
    print("Native AVR PlatformIO build and revision qualification passed",flush=True)


if __name__=="__main__":
    main()
