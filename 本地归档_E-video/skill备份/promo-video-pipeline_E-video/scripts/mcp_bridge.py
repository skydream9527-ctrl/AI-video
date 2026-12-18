"""Call one tool on a local stdio MCP server and print the result as JSON.

Works even when the MCP servers are not loaded as native tools in the current session.
Server commands are read from ~/.workbuddy/mcp.json (servers: jianying-mcp, comfy-mcp).

Usage:
  python mcp_bridge.py <jianying|comfy> <tool_name> ['{"json": "args"}']
  python mcp_bridge.py <jianying|comfy> --list

Output: {"isError": false, "result": {...}}   exit code 3 when the tool reports an error
Env:     MCP_CALL_TIMEOUT  seconds to wait for the tool (default 3600)
        MCP_CONFIG        path to the MCP config json (default from machine_config.json)
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import load_config, setup_stdout  # noqa: E402

ALIASES = {"jianying": "jianying-mcp", "comfy": "comfy-mcp"}


def _fallback(alias: str):
    """Used only when the server is missing from mcp.json."""
    wb = Path.home() / ".workbuddy"
    if alias == "jianying-mcp":
        cands = sorted((wb / "binaries" / "node" / "versions").glob("*/npx.cmd"))
        if cands:
            return ([str(cands[-1]), "--yes", "--package=@capcut/jianying-mcp@0.8.98",
                     "--registry=https://registry.npmjs.org/", "jianying-mcp"], {})
    if alias == "comfy-mcp":
        exe = wb / "mcp-servers" / "comfy-mcp" / "venv" / "Scripts" / "comfy-mcp.exe"
        if exe.exists():
            return [str(exe)], {"COMFY_BIN": str(exe.with_name("comfy.exe"))}
    return None


def _cached_npm_bin(argv):
    """Return a direct `node <bin>` argv when an exact pinned npm package is cached.

    npx re-checks the registry on every start; a 502/timeout there kills the whole
    bridge even though the exact version is already unpacked in the local _npx cache.
    Running its bin directly is equivalent, faster, and needs no network.
    Set PROMO_MCP_NO_OFFLINE=1 to force the original npx command.
    """
    if os.environ.get("PROMO_MCP_NO_OFFLINE") or not argv:
        return None
    if "npx" not in Path(str(argv[0])).name.lower():
        return None
    spec = next((a.split("=", 1)[1] for a in argv[1:]
                 if a.startswith("--package=") and a.count("@") >= 2), None)
    if not spec:
        return None
    pkg_name, _, version = spec.rpartition("@")
    if not pkg_name.startswith("@") or not version:
        return None
    cache = Path.home() / "AppData" / "Local" / "npm-cache" / "_npx"
    if not cache.is_dir():
        return None
    for pkg_json in cache.glob("*/node_modules/" + pkg_name.replace("/", "/") + "/package.json"):
        try:
            meta = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if meta.get("version") != version:
            continue
        bins = meta.get("bin") or {}
        entry = bins.get(pkg_name.split("/")[-1]) if isinstance(bins, dict) else bins
        if not entry:
            continue
        bin_path = pkg_json.parent / str(entry)
        if not bin_path.is_file():
            continue
        node = Path(str(argv[0])).parent / "node.exe"
        if not node.is_file():
            continue
        print(f"[mcp_bridge] 使用本地缓存的 {pkg_name}@{version}（绕过 registry）: {bin_path}",
              file=sys.stderr)
        return [str(node), str(bin_path)]
    return None


def resolve_server(alias: str):
    """Return (argv, extra_env) for an MCP server configured in mcp.json."""
    name = ALIASES.get(alias, alias)
    cfg_path = Path(os.environ.get("MCP_CONFIG") or load_config().get("mcp_config", str(Path.home() / ".workbuddy" / "mcp.json")))
    servers = {}
    if cfg_path.exists():
        servers = json.loads(cfg_path.read_text(encoding="utf-8")).get("mcpServers", {})
    entry = servers.get(name)
    if entry:
        argv = [entry.get("command", "")] + list(entry.get("args", []))
        offline = _cached_npm_bin(argv)
        return (offline or argv), dict(entry.get("env", {}))
    fb = _fallback(name)
    if fb:
        return fb
    known = ", ".join(servers) or "(none)"
    raise SystemExit(f"MCP 服务 '{name}' 不在 {cfg_path} 里（现有：{known}）。请先按 references/environment.md 配置 mcp.json。")


def call_mcp(server: str, tool: str, args: dict = None, timeout: float = None) -> dict:
    """Start the server, initialize, call one tool, return {"isError": bool, "result": any}."""
    if timeout is None:
        timeout = int(os.environ.get("MCP_CALL_TIMEOUT", "3600"))
    argv, env_extra = resolve_server(server)
    env = dict(os.environ)
    env.update(env_extra)
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)
    out_q: "queue.Queue[str]" = queue.Queue()
    err_q: "queue.Queue[str]" = queue.Queue()
    stderr_lines: list = []

    def pump(stream, q):
        for line in stream:
            q.put(line.rstrip())

    threading.Thread(target=pump, args=(proc.stdout, out_q), daemon=True).start()
    threading.Thread(target=pump, args=(proc.stderr, err_q), daemon=True).start()

    def drain_err():
        while True:
            try:
                stderr_lines.append(err_q.get_nowait())
            except queue.Empty:
                return

    def send(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def wait_for(msg_id, limit):
        drain_err()
        deadline = time.time() + limit
        while time.time() < deadline:
            try:
                line = out_q.get(timeout=5)
            except queue.Empty:
                drain_err()
                if proc.poll() is not None:
                    return {"_error": "server exited", "stderr": stderr_lines[-10:]}
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get("id") == msg_id:
                return data
            drain_err()
        return {"_error": "timeout", "stderr": stderr_lines[-10:]}

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "promo-video-pipeline", "version": "1.0"}}})
        if not wait_for(1, 120).get("result"):
            return {"isError": True, "result": {"_error": "initialize failed", "stderr": stderr_lines[-10:]}}
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        if tool == "--list":
            send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            resp = wait_for(2, timeout)
            return {"isError": False, "result": [t["name"] for t in resp.get("result", {}).get("tools", [])]}
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": tool, "arguments": args or {}}})
        resp = wait_for(2, timeout)
        if "_error" in resp or "error" in resp:
            return {"isError": True, "result": resp.get("_error") or resp.get("error"),
                    "stderr": stderr_lines[-10:]}
        result = resp.get("result", {})
        sc = result.get("structuredContent")
        if sc is not None:
            out = sc
        else:
            parts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
            try:
                out = json.loads(parts[0]) if len(parts) == 1 else parts
            except Exception:
                out = "\n".join(parts)
        return {"isError": bool(result.get("isError", False)), "result": out}
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> int:
    setup_stdout()
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return 0
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    server, tool = sys.argv[1], sys.argv[2]
    args = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    out = call_mcp(server, tool, args)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 3 if out.get("isError") else 0


if __name__ == "__main__":
    sys.exit(main())
