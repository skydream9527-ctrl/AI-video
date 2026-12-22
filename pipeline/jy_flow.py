#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剪映分轮提交 / 导出（edit_plan.py 生成的 rounds/rNN_request.json 一轮一条命令）。

移植自 E-video 已在 Windows 跑通的 jianying_flow.py，传输层复用本仓 jy_mcp.mjs（node 直连 stdio）。
把 004 / E-video 日志里的拦截全部固化进脚本，不再靠人手拼参数：
- requestId 剪映端全局唯一：每次提交都生成新编号（含项目指纹 + 时间 + 随机），不会 editor_request_id_conflict；
- 续轮先 get_agent_sessions(resumeBoundSession=true) 取 contextVersion / agentSessionId，submit_task 不带 name；
- agent_context_changed 自动重取上下文重提 1 次；failed 不自动重提（可能已部分执行，先看导出）；
- project_switch_required 停下（退出码 3），向用户说明并获确认后再跑 confirm-switch；
- 导出写到尚不存在的文件名（标题带时间戳），避免剪映静默加 UUID 后缀；回执只作参考，以导出文件为准。

用法（仓库根目录执行；会话与回执记在 rounds/session.json，整目录进 git）：
  python pipeline/jy_flow.py submit  <rounds/rNN_request.json> [--timeout 540]
  python pipeline/jy_flow.py export  <rounds/rNN_request.json> [--timeout 540]
  python pipeline/jy_flow.py poll    <rounds/rNN_request.json> [--timeout 540]   # 等待超时后继续跟
  python pipeline/jy_flow.py confirm-switch <rounds/rNN_request.json>          # 仅在用户确认切换草稿后
  python pipeline/jy_flow.py bind    <rounds/rNN_request.json> --project-id <id> [--host-id <id>]
退出码：0 终态；2 工具/参数错误或未受理；3 需用户确认切换草稿；4 等待超时（任务可能仍在跑，用 poll 续跟）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from jy_rounds import check_limits

KIND = "editor"
JY_MCP = Path(__file__).resolve().parent / "jy_mcp.mjs"
TERMINAL = {"completed", "failed", "error", "cancelled"}


class JyError(RuntimeError):
    pass


def call(tool: str, args: dict, timeout: int = 180) -> dict:
    """经 jy_mcp.mjs 调一次剪映 MCP 工具；参数走临时 json 文件，避免命令行转义与长度问题。"""
    fd, tmp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(args, f, ensure_ascii=False)
    try:
        r = subprocess.run(["node", str(JY_MCP), tool, "@" + tmp, str(timeout)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout + 30)
    finally:
        os.unlink(tmp)
    if r.returncode != 0:
        raise JyError(f"{tool} 调用失败：{(r.stderr or r.stdout).strip()[:1500]}")
    try:
        res = json.loads(r.stdout)
    except json.JSONDecodeError as e:
        raise JyError(f"{tool} 返回不是 JSON：{r.stdout[:800]}") from e
    if not isinstance(res, dict):
        raise JyError(f"{tool} 返回不是对象：{str(res)[:800]}")
    if res.get("isError"):
        raise JyError(f"{tool} 返回错误：{json.dumps(res, ensure_ascii=False)[:1500]}")
    return res


# ---------- 会话状态 ----------

def load_request(path: Path) -> dict:
    req = json.loads(path.read_text(encoding="utf-8-sig"))
    req["_dir"] = path.parent
    req["_project"] = path.resolve().parents[2]
    return req


def session_path(req: dict) -> Path:
    return req["_dir"] / "session.json"


def load_session(req: dict) -> dict:
    p = session_path(req)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8-sig"))
    return {"name": req["name"], "tasks": [], "exports": []}


def save_session(req: dict, session: dict) -> None:
    session_path(req).write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")


def project_tag(req: dict) -> str:
    return hashlib.md5(str(req["_project"]).encode("utf-8")).hexdigest()[:6]


def new_request_id(req: dict, kind: str) -> str:
    """剪映端 requestId 全局唯一（跨项目、跨失败轮都不能复用），每次提交都新生成。"""
    return f"aiv-{project_tag(req)}-{req['round']}-{kind}-{datetime.now():%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"


def remember(session: dict, res: dict) -> None:
    for k in ("projectId", "projectName", "timelineId", "hostConversationId"):
        if res.get(k):
            session[k] = res[k]
    if res.get("activeAgentSessionId"):
        session["agentSessionId"] = res["activeAgentSessionId"]


def record(req: dict, session: dict, kind: str, request_id: str, res: dict, extra: dict | None = None) -> None:
    remember(session, res)
    session.setdefault("tasks", []).append({
        "round": req["round"], "kind": kind, "requestId": request_id,
        "taskId": res.get("taskId") or request_id, "time": datetime.now().isoformat(timespec="seconds"),
        "status": res.get("status"), "outcome": res.get("outcome"), "code": res.get("code"),
        "lastMessage": str(res.get("lastMessage") or "")[:500], **(extra or {}),
    })
    save_session(req, session)


# ---------- 跟踪与回执 ----------

def follow(res: dict, timeout: int, task_id: str = "") -> dict:
    """顺着 heartbeat.tool/arguments 轮询到终态，返回最终回执。"""
    t0 = time.time()
    seen: set = set()
    while True:
        for ev in res.get("events") or []:
            key = (ev.get("cursor"), ev.get("message"))
            if key not in seen:
                seen.add(key)
                print(f"  #{ev.get('cursor')} {ev.get('status')}: {str(ev.get('message'))[:200]}", flush=True)
        if res.get("cardPresentation"):
            print("⚠ 剪映要求用户处理的卡片：" + json.dumps(res["cardPresentation"], ensure_ascii=False)[:1200])
        if res.get("terminal") or res.get("status") in TERMINAL:
            return res
        if time.time() - t0 > timeout:
            print(f"等待超过 {timeout}s，任务可能仍在进行：稍后运行 poll 继续跟踪", flush=True)
            sys.exit(4)
        hb = res.get("heartbeat") or {}
        tool = hb.get("tool")
        if not tool:
            return res
        args = dict(hb.get("arguments") or {})
        if tool == "get_task":
            args.setdefault("kind", KIND)  # 不要加 waitSeconds：服务端会报 Invalid scene arguments
            if task_id:
                args.setdefault("taskId", task_id)
        time.sleep(min((hb.get("pollAfterMs") or 3000) / 1000, 15))
        res = call(tool, args, timeout=150)


def code_of(res: dict) -> str:
    return str(res.get("code") or res.get("reason") or (res.get("failure") or {}).get("code") or "")


def summarize(res: dict) -> None:
    print(f"—— 回执 status={res.get('status')} outcome={res.get('outcome')} code={code_of(res) or '-'}")
    for k in ("error", "projectId", "projectName", "lastMessage"):
        if res.get(k) not in (None, ""):
            print(f"  {k}: {str(res.get(k))[:600]}")
    for m in (res.get("context") or {}).get("messages") or []:
        if m.get("role") != "user":
            print(f"  [剪映 Agent] {str(m.get('text'))[:1500]}")
    if res.get("failure"):
        print("  failure: " + json.dumps(res["failure"], ensure_ascii=False)[:1200])
    if (res.get("userGuidance") or {}).get("message"):
        print(f"  userGuidance: {res['userGuidance']['message']}")
    print("  注意：回执只作参考（常为 outcome=unverified），本轮是否落地以导出成片 + verify_export.py 为准。")


# ---------- 提交 ----------

def _prompt_and_files(req: dict) -> tuple[str, list[dict]]:
    prompt = (req["_dir"] / req["prompt_file"]).read_text(encoding="utf-8").strip()
    files = req.get("attachments") or []
    errs = check_limits(prompt, [Path(a["path"]) for a in files])
    if errs:
        raise SystemExit("[jy_flow] 本地预检未通过：" + "；".join(errs))
    return prompt, files


def _submit_new(req: dict, session: dict, prompt: str, files: list[dict]) -> tuple[str, dict]:
    session.setdefault("hostConversationId", f"aiv-{project_tag(req)}-{datetime.now():%Y%m%d%H%M}")
    rid = new_request_id(req, "edit")
    args = {"kind": KIND, "requestId": rid, "hostConversationId": session["hostConversationId"],
            "name": req["name"], "taskPhase": "execute", "prompt": prompt, "attachments": files}
    save_session(req, session)
    print(f"[jy_flow] {req['round']} 新建工程「{req['name']}」，附件 {len(files)} 个，requestId={rid}", flush=True)
    return rid, call("create_and_submit_task", args, timeout=240)


def _submit_followup(req: dict, session: dict, prompt: str, files: list[dict]) -> tuple[str, dict]:
    if not session.get("projectId"):
        raise SystemExit("[jy_flow] 尚未绑定剪映工程：先提交 r01，或用 bind 绑定已有工程")
    res: dict = {}
    rid = ""
    for attempt in range(2):
        ctx_args = {"kind": KIND, "projectId": session["projectId"], "resumeBoundSession": True}
        if session.get("hostConversationId"):
            ctx_args["hostConversationId"] = session["hostConversationId"]
        ctx = call("get_agent_sessions", ctx_args, timeout=200)
        version = (ctx.get("context") or {}).get("contextVersion")
        if not version:
            raise JyError("取不到绑定会话的 contextVersion：" + json.dumps(ctx, ensure_ascii=False)[:1200])
        rid = new_request_id(req, "edit")
        args = {"kind": KIND, "projectId": session["projectId"], "requestId": rid,
                "contextVersion": version, "taskPhase": "execute", "prompt": prompt}
        if session.get("hostConversationId"):
            args["hostConversationId"] = session["hostConversationId"]
        if ctx.get("boundAgentSessionId"):
            args["agentSessionId"] = ctx["boundAgentSessionId"]
        if files:
            args["attachments"] = files
        print(f"[jy_flow] {req['round']} 续轮提交 requestId={rid}（contextVersion …{version[-12:]}）", flush=True)
        res = call("submit_task", args, timeout=240)
        if code_of(res) != "agent_context_changed" or attempt:
            break
        print("[jy_flow] agent_context_changed：重新取会话上下文后重提 1 次")
    return rid, res


def _is_switch_required(res: dict) -> bool:
    return "project_switch_required" in (code_of(res), str(res.get("status")))


def _finish(req: dict, session: dict, rid: str, res: dict, timeout: int, kind: str) -> None:
    if _is_switch_required(res):
        session["pending_switch"] = {"round": req["round"], "receipt": res}
        save_session(req, session)
        from_id = res.get("switchFromProjectId") or (res.get("resumeAction") or {}).get("arguments", {}).get(
            "switchFromProjectId", "?")
        print(f"[jy_flow] 剪映当前打开的是另一个草稿（{from_id}）。切换会先保存它再打开本工程。\n"
              "  需先向用户说明并获确认；确认后运行：\n"
              f"  python pipeline/jy_flow.py confirm-switch {req['_dir'] / (req['round'] + '_request.json')}")
        sys.exit(3)
    if res.get("status") == "not_submitted":
        summarize(res)
        record(req, session, kind, rid, res)
        print("[jy_flow] 未受理（原因见上），修正后重跑 submit 即可，不会重复执行")
        sys.exit(2)
    final = follow(res, timeout, res.get("taskId") or rid)
    summarize(final)
    record(req, session, kind, rid, final)
    print(f"[jy_flow] 下一步：python pipeline/jy_flow.py export {req['_dir'] / (req['round'] + '_request.json')}")


def cmd_submit(req: dict, a: argparse.Namespace) -> None:
    session = load_session(req)
    prompt, files = _prompt_and_files(req)
    if req["mode"] == "new" and session.get("projectId") and not a.force:
        raise SystemExit(f"[jy_flow] 本目录已绑定剪映工程 {session['projectId']}；r01 重新新建请加 --force")
    if req["mode"] == "new":
        rid, res = _submit_new(req, session, prompt, files)
    else:
        rid, res = _submit_followup(req, session, prompt, files)
    _finish(req, session, rid, res, a.timeout, req["mode"])


def cmd_confirm_switch(req: dict, a: argparse.Namespace) -> None:
    """仅在用户已明确确认切换草稿后运行：按回执 resumeAction 打开本工程，再把本轮作为续轮提交。"""
    session = load_session(req)
    pending = session.get("pending_switch") or {}
    if pending.get("round") != req["round"]:
        raise SystemExit("[jy_flow] 没有待确认的草稿切换（或不是本轮的），无需 confirm-switch")
    receipt = pending["receipt"]
    action = receipt.get("resumeAction") or receipt.get("nextAction") or {}
    args = dict(action.get("arguments") or {})
    args["confirmed"] = True
    if receipt.get("switchFromProjectId"):
        args.setdefault("switchFromProjectId", receipt["switchFromProjectId"])
    tool = action.get("tool") or "open_project"
    # create_and_submit_task 在切换问询前就建好了目标工程；问询回执里的 projectId 是唯一可靠来源，
    # open_project 的 follow 终态回执不一定带（2026-12-22 WIN-4090D 实机：回执无 projectId，
    # 导致 session 丢失绑定、pending_switch 又被清掉，只能报「尚未绑定剪映工程」）。
    target = (receipt.get("projectId") or (receipt.get("startup") or {}).get("projectId")
              or args.get("projectId"))
    print(f"[jy_flow] 用户已确认切换草稿 → {tool}（目标工程 {target or '未知'}）", flush=True)
    opened = follow(call(tool, args, timeout=240), a.timeout)
    # 只读复核切换是否真的落地：剪映客户端可能因保存弹窗未确认而返回 project_switch_cancelled。
    # 切换失败时绝不能清掉 pending_switch，否则现场丢失、无法重试。
    state = call("get_jianying_state", {"kind": KIND}, timeout=90)
    current = state.get("projectId")
    if state.get("error") or (target and current and current != target):
        print(f"[jy_flow] 草稿切换未完成（error={state.get('error') or '-'}，当前工程={current}，目标={target}）；"
              "保留待确认现场，请在剪映里完成保存/切换后重试 confirm-switch", flush=True)
        sys.exit(3)
    remember(session, opened)
    remember(session, (receipt.get("blockedRequest") or {}).get("arguments") or {})
    if target:
        session["projectId"] = target
    if not session.get("projectId"):
        raise SystemExit("[jy_flow] 切换完成但回执未给出目标工程 ID，请用 bind 绑定后重跑")
    session.pop("pending_switch", None)
    save_session(req, session)
    prompt, files = _prompt_and_files(req)
    rid, res = _submit_followup(req, session, prompt, files)
    _finish(req, session, rid, res, a.timeout, req["mode"])


def cmd_poll(req: dict, a: argparse.Namespace) -> None:
    session = load_session(req)
    tasks = [t for t in session.get("tasks") or [] if t.get("round") == req["round"]]
    if not tasks:
        raise SystemExit(f"[jy_flow] {req['round']} 还没有提交记录")
    last = tasks[-1]
    final = follow({"heartbeat": {"tool": "get_task", "arguments": {}}}, a.timeout, last["taskId"])
    summarize(final)
    record(req, session, "poll", last["requestId"], final)


# ---------- 导出 ----------

def _export_path(final: dict, out_dir: Path, title: str) -> Path | None:
    cands = [final.get("videoPath")] + [x.get("path") for x in final.get("artifacts") or []]
    for c in cands:
        if c and Path(c).is_file():
            return Path(c)
    found = sorted(out_dir.glob(f"{title}*.mp4"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def cmd_export(req: dict, a: argparse.Namespace) -> None:
    session = load_session(req)
    if not session.get("projectId"):
        raise SystemExit("[jy_flow] 尚未绑定剪映工程，先 submit r01")
    out_dir = req["_project"] / "07_交付" / "剪映轮次"
    out_dir.mkdir(parents=True, exist_ok=True)
    title = f"{req['export_title']}_{datetime.now():%m%d_%H%M%S}"  # 新文件名，避免剪映静默加 UUID 后缀
    rid = new_request_id(req, "export")
    args = {"projectId": session["projectId"], "requestId": rid, "confirmed": True, "title": title,
            "directory": str(out_dir), "resolution": "720P", "format": "MP4", "frameRate": 24}
    print(f"[jy_flow] {req['round']} 导出 {title}.mp4 -> {out_dir}")
    final = follow(call("export_video", args, timeout=240), a.timeout)
    path = _export_path(final, out_dir, title)
    print(f"—— 导出 status={final.get('status')} phase={final.get('phase')} 文件={path or '未找到！'}")
    record(req, session, "export", rid, final, {"videoPath": str(path) if path else None})
    if path is None:
        raise SystemExit("[jy_flow] 回执称完成但没找到导出文件；到剪映里确认导出队列后重跑 export")
    session = load_session(req)
    session.setdefault("exports", []).append({"round": req["round"], "path": str(path),
                                              "time": datetime.now().isoformat(timespec="seconds")})
    save_session(req, session)
    print(f"[jy_flow] 下一步：python pipeline/verify_export.py {req['_dir'] / (req['round'] + '_request.json')}")


def cmd_bind(req: dict, a: argparse.Namespace) -> None:
    session = load_session(req)
    session["projectId"] = a.project_id
    if a.host_id:
        session["hostConversationId"] = a.host_id
    save_session(req, session)
    print(f"[jy_flow] 已绑定 projectId={a.project_id} -> {session_path(req)}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="剪映分轮提交 / 导出")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("submit", "export", "poll", "confirm-switch", "bind"):
        s = sub.add_parser(name)
        s.add_argument("request", help="rounds/rNN_request.json")
        s.add_argument("--timeout", type=int, default=540, help="等待上限秒数（单条命令 600s 上限内）")
    sub.choices["submit"].add_argument("--force", action="store_true", help="已绑定工程时仍新建（仅 r01）")
    sub.choices["bind"].add_argument("--project-id", required=True)
    sub.choices["bind"].add_argument("--host-id", default="")
    a = ap.parse_args()
    req = load_request(Path(a.request))
    handlers = {"submit": cmd_submit, "export": cmd_export, "poll": cmd_poll,
                "confirm-switch": cmd_confirm_switch, "bind": cmd_bind}
    try:
        handlers[a.cmd](req, a)
    except JyError as e:
        print(f"[jy_flow] {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
