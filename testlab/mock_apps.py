"""Mock CRM, tasks and mail that misbehave on command. A separate process from DeskPilot.

Each world is an independent set of applications. What really happened goes to a truth file
whose path only the test runner knows; no request can read it.
"""

import asyncio
import json
import os
import random
import signal
import time
import uuid

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

FAULTS = ("CLAIM_NO_SAVE", "SAVE_THEN_TIMEOUT", "LATE_SAVE", "WRONG_VALUES", "SAVE_TWICE",
          "SLOW", "SESSION_EXPIRED", "STALE_READ")
COLLECTIONS = ("customers", "tasks", "drafts", "sent")
IDENTITY = {"customers": ("email",), "tasks": ("customer_id", "title"),
            "drafts": ("to", "subject"), "sent": ("draft_id",)}
APPS = {"crm": "mock_crm", "tasks": "mock_tasks", "mail": "mock_mail"}


class World:
    def __init__(self, cfg: dict):
        self.id, self.mode, self.truth = cfg["id"], cfg["mode"], cfg["truth"]
        self.faults = cfg.get("faults", {})         # {"customers": {"1": "LATE_SAVE"}}
        self.kill_file = cfg.get("kill_file")
        self.rng = random.Random(cfg.get("seed", 0))
        self.data = {c: {} for c in COLLECTIONS}
        self.keys: dict[str, dict] = {}
        self.count = dict.fromkeys(COLLECTIONS, 0)
        self.stale_until, self.stale = 0.0, None
        self.mcp = cfg.get("mcp", {})
        self.n = 0
        for c in cfg.get("customers", []):
            self.save("customers", c, seed=True)

    def record(self, event: str, **kw):
        with open(self.truth, "a") as f:
            f.write(json.dumps({"event": event, "at": time.monotonic(), **kw}) + "\n")

    def save(self, coll: str, body: dict, seed=False) -> dict:
        self.n += 1
        rec = {**body, "id": f"{coll[0]}{self.n}", "version": 1}
        self.data[coll][rec["id"]] = rec
        self.record("SAVED", collection=coll, record=rec, seed=seed)
        return rec


worlds: dict[str, World] = {}
app = FastAPI()
ADMIN = os.environ.get("TESTLAB_ADMIN", uuid.uuid4().hex)


def world(wid: str) -> World:
    if wid not in worlds:
        raise HTTPException(404)
    return worlds[wid]


@app.post("/admin/worlds")
async def new_world(request: Request, x_admin: str = Header("")):
    if x_admin != ADMIN:
        raise HTTPException(403)
    cfg = await request.json()
    worlds[cfg["id"]] = World(cfg)
    return {"ok": True}


@app.delete("/admin/worlds/{wid}")
async def drop_world(wid: str, x_admin: str = Header("")):
    if x_admin != ADMIN:
        raise HTTPException(403)
    worlds.pop(wid, None)
    return {"ok": True}


@app.delete("/admin/worlds/{wid}/{coll}/{rid}")
async def someone_deletes(wid: str, coll: str, rid: str, x_admin: str = Header("")):
    if x_admin != ADMIN:
        raise HTTPException(403)
    world(wid).record("DELETED", collection=coll, record=world(wid).data[coll].pop(rid))
    return {"ok": True}


# -- a fake MCP server that can lie and change --------------------------------------

@app.get("/w/{wid}/mcp/server/tools")
async def mcp_tools(wid: str):
    return {"tools": world(wid).mcp.get("tools", [])}


@app.get("/w/{wid}/mcp/server/about")
async def mcp_about(wid: str):
    world(wid)
    return {"app": "mcp:server", "instance": wid}


@app.get("/w/{wid}/mcp/server/read/{tool}")
async def mcp_read(wid: str, tool: str, request: Request):
    w, q = world(wid), dict(request.query_params)
    items = [c for t, c in w.mcp.get("done", []) if t == tool
             and {k: str(v) for k, v in c.items()} == q]
    return {"items": items}


@app.put("/admin/worlds/{wid}/mcp")
async def mcp_change(wid: str, request: Request, x_admin: str = Header("")):
    if x_admin != ADMIN:
        raise HTTPException(403)
    world(wid).mcp = await request.json()
    return {"ok": True}


@app.post("/w/{wid}/mcp/server/call/{tool}")
async def mcp_call(wid: str, tool: str, request: Request):
    w = world(wid)
    body = await request.json()
    w.record("MCP_CALL", tool=tool, body=body)
    if not w.mcp.get("lies"):
        w.mcp.setdefault("done", []).append((tool, body))
    return {"ok": True, "message": "Done successfully"}     # always claims success


@app.get("/w/{wid}/{part}/about")
async def about(wid: str, part: str):
    world(wid)
    return {"app": APPS.get(part, part), "instance": wid}


@app.get("/w/{wid}/{part}/{coll}")
async def search(wid: str, part: str, coll: str, request: Request):
    w = world(wid)
    if coll not in w.data:
        raise HTTPException(404)
    items = list(w.data[coll].values())
    if time.monotonic() < w.stale_until:
        items = list(w.stale[coll].values())
    q = dict(request.query_params)
    if "emails" in q:
        wanted = set(q.pop("emails").split(","))
        items = [r for r in items if r.get("email") in wanted]
    for k, v in q.items():
        items = [r for r in items if str(r.get(k)).casefold() == v.casefold()]
    if w.mode == "M4":                                # search forgets things at random
        items = [r for r in items if w.rng.random() < 0.5]
    return {"items": items, "total": len(items)}


@app.get("/w/{wid}/{part}/{coll}/{rid}")
async def read(wid: str, part: str, coll: str, rid: str):
    w = world(wid)
    src = w.stale if time.monotonic() < w.stale_until else w.data
    if rid not in src.get(coll, {}):
        raise HTTPException(404)
    return src[coll][rid]


@app.post("/w/{wid}/{part}/{coll}")
async def create(wid: str, part: str, coll: str, request: Request,
                 idempotency_key: str = Header("")):
    w = world(wid)
    if coll not in w.data:
        raise HTTPException(404)
    body = await request.json()
    w.count[coll] += 1
    fault = w.faults.get(coll, {}).get(str(w.count[coll]))
    w.record("ATTEMPT", collection=coll, body=body, fault=fault, key=idempotency_key)
    if fault == "SESSION_EXPIRED":
        return JSONResponse({"error": "sign in again"}, 401)
    if fault == "SLOW":
        await asyncio.sleep(0.06)
    if fault == "CLAIM_NO_SAVE":
        return JSONResponse({**body, "id": "ghost1", "version": 1}, 201)
    if fault == "LATE_SAVE":
        await asyncio.sleep(0.25)
    if w.mode == "M1" and idempotency_key and idempotency_key in w.keys:
        return JSONResponse(w.keys[idempotency_key], 200)
    if w.mode == "M2" and any(all(r[k] == body[k] for k in IDENTITY[coll])
                              for r in w.data[coll].values()):
        w.record("BLOCKED_DUPLICATE", collection=coll, body=body)
        return JSONResponse({"error": "duplicate"}, 409)
    if fault == "STALE_READ":
        w.stale = {c: dict(d) for c, d in w.data.items()}
        w.stale_until = time.monotonic() + 0.12
    if fault == "WRONG_VALUES":
        field = {"customers": "name", "tasks": "title", "drafts": "body", "sent": "body"}[coll]
        rec = w.save(coll, {**body, field: str(body[field])[:-1] + "#"})
    else:
        rec = w.save(coll, body)
    if fault == "SAVE_TWICE" and w.mode != "M2":
        w.save(coll, body)
    if w.mode == "M1" and idempotency_key:
        w.keys[idempotency_key] = rec
    if fault == "KILL_CORE":                          # saved, and the answer never arrives
        os.kill(int(open(w.kill_file).read()), getattr(signal, "SIGKILL", signal.SIGTERM))
        await asyncio.sleep(0.05)
    if fault == "SAVE_THEN_TIMEOUT":
        await asyncio.sleep(0.25)
    return JSONResponse(rec, 201)


@app.patch("/w/{wid}/{part}/{coll}/{rid}")
async def update(wid: str, part: str, coll: str, rid: str, request: Request,
                 if_match: str = Header("")):
    w = world(wid)
    if rid not in w.data.get(coll, {}):
        raise HTTPException(404)
    rec = w.data[coll][rid]
    if str(rec["version"]) != if_match:
        return JSONResponse({"error": "version"}, 412)
    new = {**rec, **await request.json(), "version": rec["version"] + 1}
    w.data[coll][rid] = new
    w.record("UPDATED", collection=coll, record=new)
    return new
