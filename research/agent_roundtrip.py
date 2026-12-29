"""Exercise the subprocess using the official MCP Python client and real files.

The client can see exactly two user-selected fields. A human fixes a number,
then the client returns an old proposal, with no live folder permissions.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind import Stop
from unwind.bridge import export
from unwind.journal import Journal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


async def exercise(base, core=None):
    path = base / "field trip"
    path.mkdir()
    manifest = path / "Walk.json"
    supplies = path / "Crew.md"
    manifest.write_text('{"volunteers":48,"notes":"This detail is for the owner only."}\n')
    supplies.write_text("Water: Pending\nDelivery: After lunch\n")
    share = base / "observation.json"
    store = base / "ledger"
    with Journal(store, path, create=True) as j:
        j.capture("Original event")
        manifest.write_bytes(manifest.read_bytes().replace(b"48", b"84"))
        j.capture("Transposed count")
        read = j.read("Walk.json", "/volunteers")
        target = j.read("Crew.md", "Water")
        export(j, [read, target], share)
        before = j.current.copy()
    command = str(core) if core else sys.executable
    args = [] if core else ["-B", "-m", "unwind"]
    params = StdioServerParameters(command=command, args=args + ["mcp", str(share)], cwd=str(ROOT))
    async with stdio_client(params) as (receive, send):
        async with ClientSession(receive, send) as session:
            info = await session.initialize()
            offered = [item.name for item in (await session.list_tools()).tools]
            assert offered == ["unwind_observe", "unwind_draft"]
            observation = await session.call_tool("unwind_observe", {})
            content = observation.structuredContent
            assert len(content["fields"]) == 2 and "owner only" not in str(observation)
            assert "After lunch" not in str(observation)
            key = next(x["id"] for x in content["fields"] if x["field"] == "/volunteers")
            destination = next(x["id"] for x in content["fields"] if x["field"] == "Water")
            with Journal(store) as j:
                assert j.current == before
                correction = {"event": key}
                first = apply_plan(j, correction, {}, preview(j, correction)["approval"])
                assert verify(receipt(j, first["id"], True))["checked"]
                supplies.write_text("Water: Pending\nDelivery: At the garden gate\n")
                j.capture("Independent pickup change")
            attempt = {
                "key": "hydration.1",
                "actor": "Supplies planner",
                "writes": [
                    {
                        "target": destination,
                        "expr": {
                            "op": "concat",
                            "args": [
                                {"op": "text", "args": [{"op": "times", "args": [{"ref": key}, 2]}]},
                                " bottles",
                            ],
                        },
                    }
                ],
            }
            proposal = await session.call_tool("unwind_draft", attempt)
            assert (
                not proposal.isError
                and proposal.structuredContent["writes"][0]["proposed"] == "168 bottles"
            )
            assert "Pending" in supplies.read_text()
            denied = await session.call_tool(
                "unwind_draft",
                {
                    "actor": "Planner",
                    "key": "unavailable",
                    "writes": [{"target": destination, "expr": {"ref": "unshared"}}],
                },
            )
            assert denied.isError
    with Journal(store) as j:
        original = j.current
        request = {"kind": "proposal", "packet": proposal.structuredContent}
        p = preview(j, request)
        assert p["ready"] and len(p["writes"]) == 1 and j.current == original
        assert p["proposal"]["rows"][0]["after"] == "96 bottles"
        r = apply_plan(j, request, {}, p["approval"])
        check = verify(receipt(j, r["id"], True), j.head)
        assert check["verified_proposal_writes"] == 1
        assert supplies.read_text() == "Water: 96 bottles\nDelivery: At the garden gate\n"
        back = {"kind": "reverse", "id": r["id"]}
        apply_plan(j, back, {}, preview(j, back)["approval"])
        assert original == j.current
        try:
            preview(j, request)
        except Stop as exc:
            assert "already accepted" in str(exc)
        else:
            raise AssertionError("Reissued task accepted")
    return {
        "client": "mcp Python SDK " + version("mcp"),
        "negotiated": info.protocolVersion,
        "server": "packaged" if core else "source",
        "tools": offered,
        "fields_shared": 2,
        "fields_withheld": 2,
        "unavailable_reference_rejected": True,
        "proposal": "168 bottles",
        "corrected": "96 bottles",
        "later_delivery_preserved": True,
        "exact_reversal": True,
        "same_task_after_reversal": "held",
        "independent_verification": True,
    }


if __name__ == "__main__":
    os.umask(0o077)
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(dir=work, prefix="assistant-"))
    core = ROOT / "dist/UNWIND.app/Contents/MacOS/unwind-core" if "--bundle" in sys.argv else None
    report = asyncio.run(exercise(base, core))
    output = ROOT / "evidence" / ("agent-bundle.json" if core else "agent.json")
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    for f in base.rglob("*"):
        if f.is_file():
            f.unlink()
