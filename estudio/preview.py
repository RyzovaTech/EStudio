# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Restart-safe, payload-derived workspace review. Not a signed approval."""
import io
import json
import zipfile
from .bridge import digest,encode
from .core import ContractError

LIMIT=2*1024*1024

def initialize(b):
    b.db.execute("""CREATE TABLE IF NOT EXISTS workspace_preview(
        tx TEXT PRIMARY KEY REFERENCES transfers(tx), body TEXT NOT NULL, sha256 TEXT NOT NULL)""")

def render(row):
    raw=row["data"]
    if digest(raw)!=row["digest"]:
        raise ContractError("preview payload integrity failure")
    kind=row["kind"]
    detail={"bytes":len(raw),"sha256":row["digest"]}
    if kind.endswith("-bundle"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                entries=[i for i in z.infolist() if i.filename=="manifest.json"]
                if len(entries)!=1 or not 0<entries[0].file_size<=LIMIT:
                    raise ValueError("missing bounded manifest")
                detail["manifest"]=json.loads(z.read(entries[0]))
        except (ValueError,RuntimeError,zipfile.BadZipFile,KeyError) as exc:
            raise ContractError("invalid review manifest") from exc
    elif kind in ("design-review","electrical-report","readiness-report","interface-review","interface-result","workflow-review","kicad-project"):
        try:
            obj=json.loads(raw)
            if not isinstance(obj,dict):
                raise ValueError("expected object")
            # Large native raw evidence remains in the approved payload.
            detail["report"]={k:v for k,v in obj.items() if k not in ("native",)}
            detail["omitted_native_evidence"]="native bytes retained in receipt" if "native" in obj else None
        except (ValueError,TypeError) as exc:
            raise ContractError("invalid review report") from exc
    elif kind in ("spice-deck","firmware-source","firmware-hex","pcb","schematic","simulation","step"):
        detail["text_prefix"]=raw[:4096].decode("utf-8",errors="replace")
        detail["truncated"]=len(raw)>4096
    else:
        detail["note"]="binary artifact; inspect using trusted native tools"
    return {"schema":1,"tx":row["tx"],"artifact":row["artifact"],"kind":kind,
            "expected":row["expected"],"approval":row["approval"],"inputs":json.loads(row["inputs"]),
            "detail":detail,"manufacturing_authorized":False}

def attach(b,tx):
    body=encode(render(b.lookup(tx)))
    if len(body.encode())>LIMIT:
        raise ContractError("review preview exceeds bound")
    b.db.execute("INSERT INTO workspace_preview VALUES(?,?,?)",(tx,body,digest(body.encode())))

def load(b,row):
    stored=b.db.execute("SELECT body,sha256 FROM workspace_preview WHERE tx=?",(row["tx"],)).fetchone()
    if stored is None:
        raise ContractError("review preview missing; reject and re-stage")
    body=stored["body"]
    if digest(body.encode())!=stored["sha256"] or body!=encode(render(row)):
        raise ContractError("review preview integrity failure; reject and re-stage")
    return json.loads(body)
