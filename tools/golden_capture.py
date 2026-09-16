#!/usr/bin/env python3
"""Capture tools/list from the CURRENT legacy server as the frozen golden (recipe 3).

Legacy frame probe (T01, 2026-09-16, fastmcp 3.4.7 under $PYO): the bare sequence
initialize -> notifications/initialized -> tools/list gets exact replies; no extra
server->client requests and no batching. EOF/kill branch: the WAIT branch fired —
the server exits cleanly on stdin EOF (rc=0, ~0.4 s); the kill branch never runs.
"""
import json, os, subprocess
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYO = "/mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp/bin/python3"
import select
def read_line_with_timeout(f, sec):
    """fleet mandate (transitous T02 form): never bare readline — pytest-timeout NOT installed;
    a silent legacy server must wedge this script forever otherwise. None == timeout."""
    if not select.select([f], [], [], sec)[0]:
        return None
    return f.readline()
def rpc(p, obj):
    p.stdin.write(json.dumps(obj) + "\n"); p.stdin.flush()
    line = read_line_with_timeout(p.stdout, 15)
    assert line, f"no response within 15 s (method: {obj.get('method')})"
    return line
def main():
    p = subprocess.Popen([PYO, "-m", "ifixit_mcp.server"], cwd=REPO,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        rpc(p, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "golden", "version": "0"}}})
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"); p.stdin.flush()
        resp = json.loads(rpc(p, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}))
        tools = resp["result"]["tools"]
        out = os.path.join(REPO, "golden", "ifixit.tools.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            json.dump(tools, f, indent=2, ensure_ascii=False); f.write("\n")
        print(f"captured {len(tools)} tools -> {out}")
    finally:
        p.stdin.close()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()   # record which branch fired
if __name__ == "__main__":
    main()
