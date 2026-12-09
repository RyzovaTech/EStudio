"""Bounded cross-domain review of an external Uno D13-driven passive RC interface.

Native XML is authoritative for the fixture topology and component values.
The ideal 5 V step is not a measured GPIO waveform or physical qualification.
"""
import json
import re
import xml.etree.ElementTree as ET
from .bridge import digest, encode, identity, revision
from .core import ContractError
from .electrical import schematic_pins, board_pins, groups
from .firmware import RCDriveFixture, decode_hex
from .transient import RCTransient, validate_transient_raw

NETS={
    "drive":{("J1","1"),("R1","1")},
    "sense":{("R1","2"),("C1","1"),("J2","1")},
    "return":{("J1","2"),("C1","2"),("J2","2")},
}
ROLES={"schematic":"schematic","board":"pcb","netlist":"netlist"}
VALUES={"J1":"D13_GND","J2":"SENSE_GND"}


def derive(xml,pcb,number):
    if type(number) is not int:
        raise ContractError("integer fixture revision required")
    fw=RCDriveFixture(number)
    a=schematic_pins(xml)
    b=board_pins(pcb)
    target=sorted(tuple(sorted(p)) for p in NETS.values())
    if groups(a)!=target or groups(b)!=target:
        raise ContractError("RC schematic or PCB pin topology mismatch")
    try:
        components={}
        for comp in ET.fromstring(xml).findall("./components/comp"):
            ref=comp.attrib["ref"]
            if ref in components:
                raise ValueError("duplicate component")
            components[ref]=comp.findtext("value")
        if set(components)!={"R1","C1","J1","J2"} or any(components[k]!=v for k,v in VALUES.items()):
            raise ValueError("unexpected component/interface values")
        r,c=components["R1"],components["C1"]
        if not re.fullmatch(r"[1-9][0-9]{0,5}",r or "") or not re.fullmatch(r"[1-9][0-9]{0,5}n",c or ""):
            raise ValueError("expected ohms and nanofarads")
        resistance,cap_nf=int(r),int(c[:-1])
        # Restrict the ideal load to at least 1k ohms, and bounded RC time.
        if resistance<1000:
            raise ValueError("fixture resistance below bound")
        rc=RCTransient(5,resistance,cap_nf/1e9)
    except (ValueError,KeyError,TypeError,ET.ParseError) as exc:
        raise ContractError("invalid RC interface values: "+str(exc)) from exc
    # Native XML component values are checked against the saved PCB values too.
    from .electrical import parse_board,children
    actual={}
    for fp in children(parse_board(pcb),"footprint"):
        refs=[x[2] for x in children(fp,"property") if len(x)>=3 and x[1]=="Reference"]
        refs += [x[2] for x in children(fp,"fp_text") if len(x)>=3 and x[1]=="reference"]
        vals=[x[2] for x in children(fp,"property") if len(x)>=3 and x[1]=="Value"]
        vals += [x[2] for x in children(fp,"fp_text") if len(x)>=3 and x[1]=="value"]
        if len(set(refs))!=1 or len(set(vals))!=1 or refs[0] in actual:
            raise ContractError("ambiguous PCB component values")
        actual[refs[0]]=vals[0]
    if actual!=components:
        raise ContractError("schematic/PCB component value mismatch")
    meta={"schema":1,"scope":"ideal step and compiled GPIO interface; no hardware qualification",
          "target":"uno/atmega328p","gpio":"PB5","arduino_pin":"D13","volts":5,
          "resistance_ohm":resistance,"capacitance_nf":cap_nf,"fixture":number,
          "nets":{name:[list(p) for p in sorted(pins)] for name,pins in NETS.items()},
          "deck_sha256":digest(rc.deck()),"source_sha256":digest(fw.source())}
    return meta,rc,fw


def current(bridge,key,kind,rev,sha=None):
    identity(key)
    revision(rev,1)
    row=bridge.latest(key)
    if row is None or row["kind"]!=kind or row["rev"]!=rev or (sha is not None and row["digest"]!=sha):
        raise ContractError("wrong current artifact: "+key)
    bridge.dependencies(key,kind,rev,json.loads(row["inputs"]))
    return bridge.read(key,rev),json.loads(row["inputs"])


def stage_interface(bridge,inputs,target,expected,*,number):
    if set(inputs)!=set(ROLES) or len({v[0] for v in inputs.values()})!=3:
        raise ContractError("exact distinct interface inputs required")
    with bridge.atomic():
        data={}
        deps={}
        for role,kind in ROLES.items():
            key,rev,sha=inputs[role]
            data[role],lineage=current(bridge,key,kind,rev,sha)
            if role=="netlist" and lineage!={inputs["schematic"][0]:inputs["schematic"][1]}:
                raise ContractError("native netlist wrong schematic lineage")
            deps[key]=rev
        meta,rc,fw=derive(data["netlist"],data["board"],number)
        meta["inputs"]={k:{"id":v[0],"revision":v[1],"sha256":v[2]} for k,v in inputs.items()}
    r=bridge.stage(target,"interface-review","estudio",encode(meta).encode(),expected=expected,inputs=deps)
    return r,rc,fw


def verify_gpio(disassembly):
    """Require constant set-bit instructions for DDRB and PORTB in compiled main."""
    if not isinstance(disassembly,str) or len(disassembly)>1024*1024:
        raise ContractError("invalid AVR disassembly")
    m=re.search(r"(?m)^[0-9a-fA-F]+ <main>:\s*\n([\s\S]*?)(?=^[0-9a-fA-F]+ <[^>]+>:|\Z)",disassembly)
    if not m:
        raise ContractError("compiled main missing")
    for address in ("04","05"):
        if not re.search(r"\bsbi\s+0x0?"+address.lstrip("0")+r"\s*,\s*5\b",m.group(1),re.I):
            raise ContractError("compiled GPIO instruction missing: "+address)
    return True


def stage_result(bridge,interface,interface_rev,deck,deck_rev,wave,wave_rev,source,source_rev,
                 hex_id,hex_rev,target,expected,*,rc,fw,disassembly):
    ids=(interface,deck,wave,source,hex_id,target)
    if len(set(ids))!=len(ids) or type(rc) is not RCTransient or type(fw) is not RCDriveFixture:
        raise ContractError("distinct bounded result inputs required")
    with bridge.atomic():
        review,_=current(bridge,interface,"interface-review",interface_rev)
        meta=json.loads(review)
        deck_data,dl=current(bridge,deck,"spice-deck",deck_rev)
        source_data,sl=current(bridge,source,"firmware-source",source_rev)
        raw,wl=current(bridge,wave,"simulation",wave_rev)
        hx,hl=current(bridge,hex_id,"firmware-hex",hex_rev)
        if (dl!={interface:interface_rev} or sl!=dl or wl!={deck:deck_rev} or hl!={source:source_rev}
                or deck_data!=rc.deck() or source_data!=fw.source()
                or meta["deck_sha256"]!=digest(deck_data) or meta["source_sha256"]!=digest(source_data)):
            raise ContractError("wrong cross-domain lineage or canonical bytes")
        samples=validate_transient_raw(raw,rc)
        if decode_hex(hx).count(fw.marker)!=1:
            raise ContractError("compiled firmware marker mismatch")
        verify_gpio(disassembly)
        deps=dict(zip(ids[:-1],(interface_rev,deck_rev,wave_rev,source_rev,hex_rev)))
        result={"schema":1,"scope":meta["scope"],"interface":meta,
                "wave_sha256":digest(raw),"firmware_hex_sha256":digest(hx),
                "samples":len(samples),"final":list(samples[-1]),
                "gpio_disassembly_sha256":digest(disassembly.encode())}
    return bridge.stage(target,"interface-result","estudio",encode(result).encode(),
                        expected=expected,inputs=deps)
