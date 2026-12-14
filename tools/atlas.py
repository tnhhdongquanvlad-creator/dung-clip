#!/usr/bin/env python3
"""Minimal client for the EditAtlas MCP endpoint (Streamable HTTP, read-only).
usage: atlas.py list | atlas.py <tool> '<json args>'"""
import json, sys, urllib.request
URL = "https://edit.trysometh.ing/mcp"
HDR = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
       "MCP-Protocol-Version": "2025-06-18"}

def rpc(method, params, sid=None, _id=1):
    h = dict(HDR)
    if sid: h["Mcp-Session-Id"] = sid
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if _id is not None: body["id"] = _id
    req = urllib.request.Request(URL, json.dumps(body).encode(), h)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode(); sid = r.headers.get("Mcp-Session-Id") or sid
    if raw.lstrip().startswith("event:") or raw.lstrip().startswith("data:"):
        raw = "\n".join(l[5:] for l in raw.splitlines() if l.startswith("data:"))
    return (json.loads(raw) if raw.strip() else None), sid

def call(tool, args):
    _, sid = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "mcp-client", "version": "1.0"}})
    rpc("notifications/initialized", {}, sid, _id=None)
    if tool == "list":
        res, _ = rpc("tools/list", {}, sid, 2); return res["result"]
    res, _ = rpc("tools/call", {"name": tool, "arguments": args}, sid, 2)
    if "error" in res: return res["error"]
    out = []
    for c in res["result"].get("content", []):
        out.append(c.get("text", c))
    return "\n".join(o if isinstance(o, str) else json.dumps(o) for o in out)

if __name__ == "__main__":
    r = call(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
    print(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, indent=1))
