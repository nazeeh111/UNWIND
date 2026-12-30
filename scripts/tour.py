"""Build a self-contained, read-only tour out of actual engine responses."""

import base64
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.service import dispatch

TOUR = r"""
const tours=DATA;
window.unwindTour = async ({cmd,workspace,seq,request={},answers={},query=''})=>{
    const t=tours[workspace]||tours.quote;
    switch(cmd){
        case 'start':case 'state':return t.state;
        case 'find':return {matches:t.root?[t.root]:[],repairs:t.spec?[t.spec]:[],suggestion:t.suggestion};
        case 'history':return t.history[seq];
        case 'consider':return t.flex;
        case 'preview':{
          if(request.honor&&t.plans.rules)return t.plans.rules;
          if(request.defer&&t.plans.deferred)return t.plans.deferred;
          if(request.adjust&&t.plans.flex)return t.plans.flex;
          const key=Object.entries(answers).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([k,v])=>k+'='+v).join('&')+(request.partial?'*':'');
          if(t.plans[key])return t.plans[key];
          throw Error('Choose an available branch in this example.');
        }
        default:throw Error('Open the Mac app to use this control.');
    }
};
"""


def script(s):
    return s.replace("</script", r"<\/script")


def hash_src(s):
    return "'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'"


def collect(base, kind, query):
    state = dispatch(base, {"cmd": "demo", "example": kind})
    identity = state["id"]

    def call(cmd, **kw):
        return dispatch(base, {"cmd": cmd, "workspace": identity, **kw})

    lookup = call("find", query=query)
    if kind in ("quote", "packing", "rethink"):
        if kind == "rethink":
            state["receipts"] = []
        first = spec = None
        req = lookup["suggestion"]["request"]
    elif kind == "late":
        spec = first = None
        req = {"kind": "proposal", "packet": state["offer"]}
        state["receipts"] = []
    elif kind in ("roster", "passes"):
        spec = lookup["repairs"][0]
        if kind == "passes":
            spec["strategy"] = "one"
        req = spec
        first = None
    else:
        spec = None
        first = lookup["matches"][0]
        req = {"kind": "undo", "event": first["id"]}
    plans = {}

    def visit(answers):
        key = "&".join(k + "=" + str(i) for k, i in sorted(answers.items()))
        if key in plans:
            return
        p = call("preview", request=req, answers=answers)
        plans[key] = p
        if q := p["question"]:
            for opt in q["options"]:
                visit({**answers, q["key"]: opt["index"]})
            if p.get("alignment", {}).get("released"):
                plans[key + "*"] = call("preview", request={**req, "partial": True}, answers=answers)
                assert plans[key + "*"]["ready"]
        elif p.get("proposal"):
            plans["deferred"] = call("preview", request={**req, "defer": p["proposal"]["held"]})
            assert plans["deferred"]["ready"]
        else:
            assert p["ready"], (kind, answers, p["errors"])
            if kind in ("packing", "quote"):
                assert len(p["writes"]) == 3, (kind, p["quote"]["held"])

    visit({})
    flex = None
    if kind == "seating":
        honor = [c["id"] for c in plans[""]["conflicts"]]
        plans["rules"] = call("preview", request={**req, "honor": honor})
        assert plans["rules"]["ready"]
    if kind == "kits":
        f = plans[""]["flexible"]
        key = next(
            t["id"] for t in f["targets"] if t["path"] == "Estimate.xlsx" and t["field"] == "sheet1!B3"
        )
        spec_flex = {
            "schema": "unwind.flex/1",
            "levers": [
                {
                    "event": f["inputs"][0]["id"],
                    "options": [{"value": str(n), "cost": n} for n in (1, 2, 3)],
                }
            ],
            "limits": [{"event": key, "atMost": 116}],
        }
        flex = call("consider", request=req, spec=spec_flex)
        flex.pop("head")
        plans["flex"] = call("preview", request=flex["noQuestion"])
        assert plans["flex"]["ready"]
    for plan in plans.values():
        for remove in ("folder", "location", "head", "approval"):
            plan.pop(remove, None)
    state.pop("historyPath", None)
    state.update(folder="Example · no file access", id=kind, workspaces=[], summary={})
    return {
        "state": state,
        "root": first,
        "suggestion": lookup.get("suggestion") if kind in ("quote", "packing", "rethink") else None,
        "flex": flex,
        "spec": spec,
        "plans": plans,
        "history": {str(r["seq"]): call("history", seq=r["seq"]) for r in state["history"]},
    }


def create():
    work = ROOT / ".work"
    work.mkdir(mode=0o700, exist_ok=True)
    base = Path(tempfile.mkdtemp(dir=work, prefix="tour-build-"))
    cases = {
        "packing": "We ordered 72 prints, not 96. Keep the negotiated percentage.",
        "quote": "I put 42 mugs instead of 24 on the quote. Keep the negotiated discount.",
        "rethink": "The discount was $63 off.",
        "roster": "I sorted the email column by itself",
        "dinner": "I typed 81 guests instead of 18 for Mom’s birthday",
        "seating": "I mistyped the guest count for dinner",
        "harbor": "I mixed up the ferry pier",
        "late": "I corrected the attendance to 48. Don’t let a late assistant put 84 back.",
        "kits": "I entered 71 students instead of 17. I can’t remember the pack size.",
        "passes": "The pass column got scrambled. I can only ask one person.",
        "moving": "The assistant moved the key pickup a week too late",
    }
    data = {kind: collect(base, kind, query) for kind, query in cases.items()}
    workspaces = [
        {"id": kind, "kind": kind, "name": case["state"]["name"]} for kind, case in data.items()
    ]
    for story in data.values():
        story["state"]["workspaces"] = workspaces
    payload = script(TOUR.replace("DATA", json.dumps(data, ensure_ascii=True, separators=(",", ":"))))
    assert str(ROOT) not in payload
    css = (ROOT / "ui/app.css").read_text()
    js = script((ROOT / "ui/app.js").read_text())
    csp = (
        "default-src 'none'; script-src "
        + hash_src(payload)
        + " "
        + hash_src(js)
        + "; style-src "
        + hash_src(css)
        + "; base-uri 'none'; object-src 'none'; form-action 'none'"
    )
    body = (ROOT / "ui/index.html").read_text()
    body = re.sub(r'content="default-src [^"]+"', 'content="' + csp + '"', body)
    body = body.replace('<link rel="stylesheet" href="app.css">', "<style>" + css + "</style>")
    body = body.replace('<script defer src="app.js"></script>', "")
    body = body.replace("</body>", "<script>" + payload + "</script><script>" + js + "</script></body>")
    body = body.replace("<title>UNWIND</title>", "<title>UNWIND · Read-only tour</title>")
    (ROOT / "dist").mkdir(exist_ok=True)
    target = ROOT / "dist" / "UNWIND Preview.html"
    target.write_text(body)
    print(target, len(body), "characters")
    for f in base.rglob("*"):
        if f.is_file():
            f.unlink()


if __name__ == "__main__":
    create()
