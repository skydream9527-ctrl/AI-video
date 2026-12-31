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

import asset_paths
from jy_rounds import check_limits
from jy_progress import ACTIVE, FAILED, last_task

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
    from orchestrator import save

    save(session_path(req), session)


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
    files = []
    for item in req.get("attachments") or []:
        p = (asset_paths.checked(req["_project"], item) if "sha256" in item
             else asset_paths.resolve(req["_project"], item))
        files.append({"name": item["name"], "path": str(p)})
    errs = check_limits(prompt, [Path(a["path"]) for a in files])
    if errs:
        raise SystemExit("[jy_flow] 本地预检未通过：" + "；".join(errs))
    return prompt, files


def _submit_new(req: dict, session: dict, prompt: str, files: list[dict]) -> tuple[str, dict]:
    session.setdefault("hostConversationId", f"aiv-{project_tag(req)}-{datetime.now():%Y%m%d%H%M}")
    rid = new_request_id(req, "edit")
    args = {"kind": KIND, "requestId": rid, "hostConversationId": session["hostConversationId"],
            "name": req["name"], "taskPhase": "execute", "prompt": prompt, "attachments": files}
    _before_edit(req, session, rid)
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
        if ctx.get("projectId") and ctx["projectId"] != session["projectId"]:
            raise JyError("会话工程与目标草稿不一致，请在剪映核对当前工程")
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
        _before_edit(req, session, rid)
        res = call("submit_task", args, timeout=240)
        if code_of(res) != "agent_context_changed" or attempt:
            break
        session.pop("pending_edit", None)
        save_session(req, session)
        print("[jy_flow] agent_context_changed：重新取会话上下文后重提 1 次")
    return rid, res


def _is_switch_required(res: dict) -> bool:
    return "project_switch_required" in (code_of(res), res.get("status"), res.get("error"))


def switch_details(pending: dict) -> dict:
    """兼容旧 session 和不同版本的剪映问询回执。"""
    receipt = pending["receipt"]
    action = receipt.get("resumeAction") or receipt.get("nextAction") or {}
    args = action.get("arguments") or {}
    target = (receipt.get("projectId") or (receipt.get("startup") or {}).get("projectId")
              or args.get("projectId"))
    info = {"round": pending["round"], "target_project": target,
            "from_project": receipt.get("switchFromProjectId") or args.get("switchFromProjectId")}
    if pending.get("manual_required"):
        info.update(reason=pending["manual_required"], resume="confirm-switch",
                    guidance="请在剪映保存并关闭原草稿，或手动打开目标。处理后再用原轮号 confirm-switch 续接，勿重新 submit。")
    return info


def _stop_for_switch(session: dict) -> None:
    pending = session.get("pending_switch")
    if pending:
        info = switch_details(pending)
        print(f"[jy_flow] {info['round']} 待切换草稿（{info['from_project']} → {info['target_project']}）。"
              "切换会先保存当前草稿。获得用户授权后运行本轮 confirm-switch，勿重复 submit。", flush=True)
        sys.exit(3)


def _require_idle_round(req: dict, session: dict) -> None:
    if session.get("pending_edit"):
        print("[jy_flow] 提交回执未返回，先按原请求 poll，勿重复创建工程")
        sys.exit(4)
    last = last_task(session, req["round"])
    if last and last.get("status") in ACTIVE:
        print(f"[jy_flow] {req['round']} 已有任务 {last['taskId']}，请先 poll 续查")
        sys.exit(4)


def _before_edit(req, session, rid):
    # A broken transport may still leave a running task on the client.
    session["pending_edit"] = {"round": req["round"], "requestId": rid}
    save_session(req, session)


def _check_result(result):
    if result.get("status") in FAILED:
        raise JyError(f"剪辑失败，请核对回执与当前草稿：{code_of(result) or result['status']}")
    if result.get("status") != "completed":
        print("[jy_flow] 编辑尚未确认完成，请用 poll 续查原任务")
        sys.exit(4)


def _finish(req: dict, session: dict, rid: str, res: dict, timeout: int, kind: str) -> None:
    session.pop("pending_edit", None)
    if _is_switch_required(res):
        session["pending_switch"] = {"round": req["round"], "receipt": res, "requestId": rid}
        save_session(req, session)
        _stop_for_switch(session)
    session.pop("pending_switch", None)
    if res.get("status") == "not_submitted":
        summarize(res)
        record(req, session, kind, rid, res)
        print("[jy_flow] 回执为未受理，请先 poll 并检查剪映任务，避免重复执行")
        sys.exit(2)
    # 先持久化受理回执。即使轮询超时或断线，poll 也能找到原任务。
    record(req, session, kind, rid, res)
    final = follow(res, timeout, res.get("taskId") or rid)
    summarize(final)
    if final is not res:
        session["tasks"].pop()
        record(req, session, kind, rid, {"taskId": res.get("taskId"), **final})
    _check_result(final)
    print(f"[jy_flow] 下一步：python pipeline/jy_flow.py export {req['_dir'] / (req['round'] + '_request.json')}")


def cmd_submit(req: dict, a: argparse.Namespace) -> None:
    session = load_session(req)
    _stop_for_switch(session)
    _require_idle_round(req, session)
    if session.get("pending_export"):
        raise JyError("上一轮仍在导出，请先 poll 并验收")
    prompt, files = _prompt_and_files(req)
    if req["mode"] == "new" and session.get("projectId") and not a.force:
        raise SystemExit(f"[jy_flow] 本目录已绑定剪映工程 {session['projectId']}；r01 重新新建请加 --force")
    if req["mode"] == "new":
        rid, res = _submit_new(req, session, prompt, files)
    else:
        rid, res = _submit_followup(req, session, prompt, files)
    _finish(req, session, rid, res, a.timeout, req["mode"])


def _current_project(state: dict) -> str | None:
    project, draft = state.get("projectId"), state.get("draftId")
    if project and draft and project != draft:
        return None
    return project or draft


def _editor_busy(state: dict) -> bool:
    switch = state.get("taskSwitch") or {}
    return bool(state.get("activeTaskId") or state.get("openingProjectId")
                or (isinstance(switch, dict) and switch.get("busy")))


# 客户端 /editor/state 的 error 是「上一次」打开/切换尝试的残留码，不代表本次结果。
# 服务端 server.mjs 的 openFailure()：close_current_project_first 会转成 project_switch_required
# 并给出 resumeAction=open_project(confirmed=true, switchFromProjectId=...)；
# 用户在剪映保存确认框点取消则残留 project_switch_cancelled。
# 把这两类残留码当成不可恢复错误，会让 confirm-switch 永远不发起 open_project，
# 于是 confirm_switch 死锁（2026-12-23 实机复现）。
SWITCH_RESIDUAL_ERRORS = frozenset({"", "project_switch_cancelled", "close_current_project_first"})


def _residual(error) -> bool:
    return error is None or (isinstance(error, str) and error in SWITCH_RESIDUAL_ERRORS)


def cmd_confirm_switch(req: dict, a: argparse.Namespace) -> None:
    """仅在用户已明确确认切换草稿后运行：按回执 resumeAction 打开本工程，再把本轮作为续轮提交。"""
    session = load_session(req)
    _require_idle_round(req, session)
    pending = session.get("pending_switch") or {}
    if pending.get("round") != req["round"]:
        raise SystemExit("[jy_flow] 没有待确认的草稿切换（或不是本轮的），无需 confirm-switch")
    receipt = pending["receipt"]
    action = receipt.get("resumeAction") or receipt.get("nextAction") or {}
    args = dict(action.get("arguments") or {})
    info = switch_details(pending)
    target, source = info["target_project"], info["from_project"]
    if (not target or action.get("tool", "open_project") != "open_project"
            or args.get("projectId", target) != target
            or (receipt.get("startup") or {}).get("projectId", target) != target
            or args.get("switchFromProjectId", source) != source):
        raise JyError("切换回执缺少目标或工程信息冲突，请核对 session.json")
    prompt, files = _prompt_and_files(req)
    # 用户可能已在客户端手动完成切换。只对已授权的原草稿执行 open_project。
    state = call("get_jianying_state", {"kind": KIND}, timeout=90)
    current = _current_project(state)
    opened = {}
    did_open = False
    if _editor_busy(state):
        print("[jy_flow] 客户端仍在执行任务或打开工程，保留原回执，待客户端空闲后续接")
        sys.exit(3)
    if pending.get("manual_required") and current == source and current != target and source:
        print("[jy_flow] " + info["guidance"])
        sys.exit(3)
    if current != target and _residual(state.get("error")):
        if source and current == source:
            # 仍停在已授权的原草稿：按 resumeAction 让剪映走自己的保存/关闭流程。
            args.update(kind=KIND, projectId=target, confirmed=True, switchFromProjectId=source)
            print(f"[jy_flow] 用户已确认切换草稿 → open_project（目标工程 {target}；"
                  f"客户端残留 error={state.get('error') or '-'}，按 resumeAction 重试）", flush=True)
            opened = follow(call("open_project", args, timeout=240), a.timeout)
            did_open = True
        elif (not state.get("projectId") and not state.get("draftId")
              and state.get("ready") is False):
            # 用户已按提示手动关闭当前草稿：无需 confirmed/switchFromProjectId，
            # 普通 open_project 即可，不会关闭任何其他工程。
            plain = {"kind": KIND, "projectId": target}
            if session.get("hostConversationId"):
                plain["hostConversationId"] = session["hostConversationId"]
            print(f"[jy_flow] 当前无打开的草稿 → open_project（目标工程 {target}）", flush=True)
            opened = follow(call("open_project", plain, timeout=240), a.timeout)
            did_open = True
        if did_open:
            state = call("get_jianying_state", {"kind": KIND}, timeout=90)
            current = _current_project(state)
    # 切换是否成功以「当前工程 == 目标 + ready」为准；state.error 只是客户端残留字段。
    # 只有非残留（未知/致命）错误才阻断，避免切换已成功却被旧 error 误判为失败。
    err_open, err_state = opened.get("error"), state.get("error")
    fatal = (None if _residual(err_open) else err_open) or (None if _residual(err_state) else err_state)
    if (fatal or current != target or _editor_busy(state)
            or opened.get("status") in {"cancelled", "error", "failed"}
            or code_of(opened) == "project_switch_cancelled" or state.get("ready") is False):
        # A client-side cancellation needs a change of editor state, not another modal.
        if (did_open and source and current == source and
                (err_state == "project_switch_cancelled" or code_of(opened) == "project_switch_cancelled"
                 or opened.get("status") == "cancelled")):
            pending["manual_required"] = "project_switch_cancelled"
            save_session(req, session)
        print(f"[jy_flow] 草稿切换未完成（error={fatal or err_state or err_open or '-'}，"
              f"当前工程={current}，目标={target}）；"
              "待确认记录已保留，请在剪映里核对并打开目标工程后重试 confirm-switch", flush=True)
        sys.exit(3)
    remember(session, opened)
    remember(session, (receipt.get("blockedRequest") or {}).get("arguments") or {})
    session["projectId"] = target
    rid, res = _submit_followup(req, session, prompt, files)
    _finish(req, session, rid, res, a.timeout, req["mode"])


def cmd_poll(req: dict, a: argparse.Namespace) -> None:
    session = load_session(req)
    if (session.get("pending_export") or {}).get("round") == req["round"]:
        return cmd_export(req, a)
    unknown = session.get("pending_edit")
    if unknown and unknown["round"] != req["round"]:
        raise JyError("请先续查等待回执的原轮次")
    last = unknown or last_task(session, req["round"])
    if not last:
        raise SystemExit(f"[jy_flow] {req['round']} 还没有提交记录")
    task = last.get("taskId") or last["requestId"]
    final = follow({"heartbeat": {"tool": "get_task", "arguments": {}}}, a.timeout, task)
    summarize(final)
    if (final.get("requestId") and final["requestId"] != last["requestId"]
            or last.get("taskId") and last["taskId"] != last["requestId"]
            and final.get("taskId") and final["taskId"] != task):
        raise JyError("续查回执与原任务不符，保留原请求并核对剪映客户端")
    if unknown and _is_switch_required(final):
        _finish(req, session, last["requestId"], final, a.timeout, "poll")
    if (session.get("projectId") and final.get("projectId")
            and session["projectId"] != final["projectId"]):
        raise JyError("续查回执属于其他工程，请核对原草稿")
    if unknown:
        confirmed_failure = (final.get("status") in FAILED
                             and final.get("requestId") == last["requestId"])
        if final.get("status") not in ACTIVE | {"completed"} and not confirmed_failure:
            raise JyError("原提交受理情况未确认，请核对客户端，保留请求号")
        session.pop("pending_edit")
        session.pop("pending_switch", None)
    record(req, session, "poll", last["requestId"], {"taskId": task, **final})
    _check_result(final)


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
    _stop_for_switch(session)
    _require_idle_round(req, session)
    last = last_task(session, req["round"])
    if last and last.get("status") != "completed":
        raise JyError("该轮编辑未成功，请先核对任务回执")
    if not session.get("projectId"):
        raise SystemExit("[jy_flow] 尚未绑定剪映工程，先 submit r01")
    out_dir = req["_project"] / "07_交付" / "剪映轮次"
    out_dir.mkdir(parents=True, exist_ok=True)
    pending = session.get("pending_export")
    if pending:
        if pending["round"] != req["round"] or pending["projectId"] != session["projectId"]:
            raise JyError("还有其他轮次或工程的导出任务，请先核对 session.json")
        title, rid = pending["title"], pending["requestId"]
    else:
        title = f"{req['export_title']}_{datetime.now():%m%d_%H%M%S}"
        rid = new_request_id(req, "export")
    args = {"projectId": session["projectId"], "requestId": rid, "confirmed": True, "title": title,
            "directory": str(out_dir), "resolution": "720P", "format": "MP4", "frameRate": 24}
    print(f"[jy_flow] {req['round']} 导出 {title}.mp4 -> {out_dir}")
    # 导出靠同一 requestId 续查，不能用上一条剪辑任务的 taskId。
    session["pending_export"] = {"round": req["round"], "projectId": session["projectId"],
                                 "requestId": rid, "title": title}
    save_session(req, session)
    initial = call("export_video", args, timeout=240)
    final = follow(initial, a.timeout)
    path = _export_path(final, out_dir, title)
    print(f"—— 导出 status={final.get('status')} phase={final.get('phase')} 文件={path or '未找到！'}")
    if not final.get("terminal") and final.get("status") not in TERMINAL | {"not_submitted"}:
        print("[jy_flow] 导出尚未完成，请用 poll 续查同一任务")
        sys.exit(4)
    session.pop("pending_export", None)
    if path is None or final.get("status") != "completed":
        record(req, session, "export", rid, final, {"export_failed": True})
        raise JyError(f"导出未完成或缺少文件（{final.get('status')}），请检查剪映导出队列")
    ref = (asset_paths.reference(req["_project"], path) if path.is_relative_to(req["_project"])
           else {"path": str(path)})
    session.setdefault("exports", []).append({"round": req["round"], **ref, "requestId": rid,
                                              "time": datetime.now().isoformat(timespec="seconds")})
    record(req, session, "export", rid, final, {"videoPath": str(path)})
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
