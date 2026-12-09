"""Deterministic generated flat KiCad fixture, with embedded passive symbols."""
from uuid import uuid5,NAMESPACE_URL

def uid(name):
    return str(uuid5(NAMESPACE_URL,"estudio-e5f2/"+name))

def prop(name,value,x=0,y=0):
    return f'(property "{name}" "{value}" (at {x} {y} 0) (effects (font (size 1.27 1.27))))'

PARTS=(("J1","Header","D13_GND",50.8,50.8,("DRIVE","RETURN")),
       ("R1","R","1000",76.2,50.8,("DRIVE","SENSE")),
       ("C1","C","1000n",101.6,50.8,("SENSE","RETURN")),
       ("J2","Header","SENSE_GND",127,50.8,("SENSE","RETURN")))

def schematic():
    root=uid("root")
    lib=[]
    for kind,ref in (("Header","J"),("R","R"),("C","C")):
        pins=[]
        for n,y,a in ((1,3.81,270),(2,-3.81,90)):
            pins.append(f'(pin passive line (at 0 {y} {a}) (length 1.27) (name "~" (effects (font (size 1.27 1.27)))) (number "{n}" (effects (font (size 1.27 1.27)))))')
        lib.append(f'(symbol "Estudio:{kind}" (pin_numbers hide) (pin_names (offset 0)) (in_bom yes) (on_board yes) {prop("Reference",ref)} {prop("Value",kind)} (symbol "{kind}_0_1" (rectangle (start -1.016 -2.54) (end 1.016 2.54) (stroke (width 0.254) (type default)) (fill (type none)))) (symbol "{kind}_1_1" {" ".join(pins)}))')
    body=[]
    instances=[]
    for ref,kind,value,x,y,nets in PARTS:
        footprint="Estudio:"+kind
        fields=prop("Reference",ref,x+2.54,y)+prop("Value",value,x+2.54,y+2.54)+prop("Footprint",footprint,x,y)
        body.append(f'(symbol (lib_id "Estudio:{kind}") (at {x} {y} 0) (unit 1) (in_bom yes) (on_board yes) (uuid {uid(ref)}) {fields} (pin "1" (uuid {uid(ref+"1")})) (pin "2" (uuid {uid(ref+"2")})))')
        instances.append(f'(path "/{uid(ref)}" (reference "{ref}") (unit 1) (value "{value}") (footprint "{footprint}"))')
        for index,net in enumerate(nets):
            sign=-1 if index==0 else 1
            y1=y+sign*3.81
            y2=y+sign*8.89
            body.append(f'(wire (pts (xy {x} {y1:.4f}) (xy {x} {y2:.4f})) (stroke (width 0) (type default)) (uuid {uid(ref+net+"wire")}))')
            body.append(f'(label "{net}" (at {x} {y2:.4f} 0) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid {uid(ref+net+"label")}))')
    return ('(kicad_sch (version 20220904) (generator eeschema) (uuid '+root+') (paper "A4") (lib_symbols '+''.join(lib)+') '+''.join(body)+' (sheet_instances (path "/" (page "1"))) (symbol_instances '+''.join(instances)+'))').encode()

def pcb():
    # Connectivity fixture, deliberately not a routed production board.
    nets={"DRIVE":1,"SENSE":2,"RETURN":3}
    parts=[]
    for idx,(ref,kind,value,_,__,names) in enumerate(PARTS):
        pads=[]
        for i,name in enumerate(names,1):
            pads.append(f'(pad "{i}" smd rect (at {2.54*(i-1)} 0) (size 1.5 1.5) (layers "F.Cu" "F.Paste" "F.Mask") (net {nets[name]} "/{name}") (tstamp {uid(ref+"pad"+str(i))}))')
        parts.append(f'(footprint "Estudio:{kind}" (layer "F.Cu") (at {100+8*idx} 100) (tstamp {uid(ref+"fp")}) (path "/{uid(ref)}") (fp_text reference "{ref}" (at 0 -2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15)))) (fp_text value "{value}" (at 0 2) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15)))) {" ".join(pads)})')
    return ('(kicad_pcb (version 20221018) (generator pcbnew) (general (thickness 1.6)) (paper "A4") (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (35 "F.Paste" user) (37 "F.SilkS" user) (39 "F.Mask" user) (44 "Edge.Cuts" user) (49 "F.Fab" user)) (setup (pad_to_mask_clearance 0)) (net 0 "") '+''.join(f'(net {i} "/{n}")' for n,i in nets.items())+' '+''.join(parts)+' (gr_rect (start 95 95) (end 132 110) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts")))').encode()
