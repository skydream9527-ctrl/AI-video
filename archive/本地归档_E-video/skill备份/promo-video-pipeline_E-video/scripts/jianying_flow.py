"""Drive 剪映专业版 through jianying-mcp: new project + edit brief, follow-up rounds, export.

The editing itself is done by 剪映's built-in editing Agent; this script only submits briefs,
follows the heartbeat, and records what came back. Draft files are encrypted — never edit them.

Before the FIRST call of a conversation that sends anything to 剪映, the mandatory notice in
SKILL.md must have been relayed to the user verbatim.

State is kept in <项目>/06_剪映工程/jianying_state.json (projectId, timeline, task history).

Usage (--project defaults to the nearest ancestor folder holding 00_项目说明.md):
  python jianying_flow.py state                               # editor / project / agent readiness
  python jianying_flow.py list [--query 关键词]               # recent local projects
  python jianying_flow.py new --name 工程名 --prompt-file 剪辑需求.md \
         [--slices-dir 04_切片视频] [--attachments a.mp4 b.mp4] [--timeout 420]
  python jianying_flow.py followup --prompt-file 补充要求.md [--timeout 420]
  python jianying_flow.py bind --project-id <id> --name <工程名> [--host-id <id>]   # re-bind an existing project
  python jianying_flow.py poll --task-id <id> [--timeout 420]
  python jianying_flow.py export --dir 07_交付 --title final_竖版9x16 \
         [--resolution 1080P --format MP4 --fps 24]

Exit codes: 0 terminal, 2 tool error, 4 wait timeout (task may still be running — poll again).
"""
import argparse
import json
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import find_project, setup_stdout  # noqa: E402
from mcp_bridge import call_mcp  # noqa: E402

KIND = "editor"


def call(tool, args, timeout=180):
    return call_mcp("jianying", tool, args, timeout=timeout)


def state_path(project: Path) -> Path:
    return project / "06_剪映工程" / "jianying_state.json"


def load_state(project: Path) -> dict:
    p = state_path(project)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"project": str(project), "tasks": []}


def save_state(project: Path, state: dict) -> None:
    p = state_path(project)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def next_request_id(state: dict, kind: str) -> str:
    """剪映端 requestId 全局唯一，且 Agent 内部的拓展工具也会消耗同一 stem 下的编号。

    实测两种撞号：跨工程 `editor_request_id_conflict`；同一工程续轮时
    `requestId already belongs to different input`（剪映端已把 -002 等编号
    用于内部请求）。因此**每轮都生成全新唯一编号**，不再用「固定 stem + 递增」。
    """
    return f"pv-{kind}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"


TASK_TEXT_MAX = 2999  # jianying-mcp TASK_TEXT_MAX_LENGTH；按 JS Array.from(prompt).length 计


def js_length(s: str) -> int:
    """JS 字符串长度：BMP 外字符（emoji 等）算 2，与剪映端校验口径一致。"""
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


def read_prompt(a) -> str:
    if getattr(a, "prompt", None):
        text = a.prompt
    elif getattr(a, "prompt_file", None):
        text = Path(a.prompt_file).read_text(encoding="utf-8").strip()
    elif getattr(a, "prompt_stdin", False):
        text = sys.stdin.read().strip()
    else:
        raise SystemExit("请用 --prompt-file / --prompt / --prompt-stdin 提供剪辑要求")
    n = js_length(text)
    if n > TASK_TEXT_MAX:
        raise SystemExit(f"需求文本 {n} 字符，超过剪映上限 {TASK_TEXT_MAX}（提交会被整单拒绝）。"
                         "精简：长片改用预拼版需求（1 条粗剪 + 字幕表 + BGM），删掉过程性描述。")
    print(f"需求文本 {n}/{TASK_TEXT_MAX} 字符")
    return text


def check_attachments(files: list) -> None:
    if len(files) > 10:
        raise SystemExit(f"附件 {len(files)} 个，超过剪映每批上限 10（整单不会被提交）。"
                         "长片先本地预拼成 1 条粗剪，或分批 new/followup 导入。")


def show(res: dict, seen_events: set, seen_cards: set) -> None:
    for ev in res.get("events") or []:
        key = (ev.get("cursor"), ev.get("message"))
        if key in seen_events:
            continue
        seen_events.add(key)
        print(f"  #{ev.get('cursor')} {ev.get('status')}: {str(ev.get('message'))[:200]}")
    card = res.get("cardPresentation")
    if card and card.get("cardId") not in seen_cards:
        seen_cards.add(card.get("cardId"))
        print("⚠ 需要用户处理的卡片：" + json.dumps(card, ensure_ascii=False)[:1200])


def follow(res, timeout: int, task_id: str = "") -> dict:
    """Follow heartbeat.tool/arguments until terminal; returns the final receipt."""
    t0 = time.time()
    seen_events, seen_cards = set(), set()
    while True:
        if not isinstance(res, dict):
            print("返回内容不是对象：" + json.dumps(res, ensure_ascii=False)[:800])
            return {"terminal": True, "status": "unknown"}
        show(res, seen_events, seen_cards)
        if res.get("terminal"):
            return res
        if time.time() - t0 > timeout:
            print(f"等待超过 {timeout}s，任务可能仍在进行：稍后用 poll --task-id {task_id} 继续查询")
            sys.exit(4)
        hb = res.get("heartbeat") or {}
        tool = hb.get("tool")
        if not tool:
            print("回执没有后续 heartbeat，停止等待")
            return res
        args = dict(hb.get("arguments") or {})
        if tool == "get_task":
            # Never add waitSeconds: the server rejects it ("Invalid scene arguments").
            args.setdefault("kind", KIND)
            if task_id:
                args.setdefault("taskId", task_id)
        print(f"  … {int(time.time() - t0)}s 等待中，下一步 {tool}")
        time.sleep(min((hb.get("pollAfterMs") or 3000) / 1000, 15))
        r = call(tool, args, timeout=150)
        res = r.get("result", r)
        if r.get("isError") or not isinstance(res, dict):
            print("工具调用出错：" + json.dumps(r, ensure_ascii=False)[:1500])
            sys.exit(2)


def summarize(res: dict) -> None:
    print("—— 回执摘要 ——")
    print(f"status={res.get('status')}  outcome={res.get('outcome')}  terminal={res.get('terminal')}")
    for k in ("error", "code", "accepted", "projectId", "projectName", "timelineId", "lastMessage"):
        if res.get(k) not in (None, ""):
            print(f"{k}: {res.get(k)}")
    steps = [f"[{s.get('status')}] {s.get('title')}" for s in res.get("steps") or []]
    if steps:
        print("steps: " + " | ".join(steps))
    for m in (res.get("context") or {}).get("messages") or []:
        if m.get("role") != "user":
            print(f"[剪映 Agent {m.get('role')}] {str(m.get('text'))[:1500]}")
    if res.get("failure"):
        print("failure: " + json.dumps(res["failure"], ensure_ascii=False)[:1200])
    ug = res.get("userGuidance") or {}
    if ug.get("message"):
        print(f"userGuidance: {ug.get('message')}")
    if res.get("status") == "not_submitted":
        print("任务未被受理（上面是剪映给出的原因）；修正后可重新提交，不会产生重复执行。")
        sys.exit(2)
    if res.get("outcome") == "unverified":
        print("注意：剪映把结果标为「未核实」——导出后必须用 video_qa.py 抽帧核对，不能只信回复。")


def record(state: dict, project: Path, kind: str, request_id: str, res: dict, extra: dict = None) -> None:
    for k in ("projectId", "projectName", "timelineId", "hostConversationId"):
        if res.get(k):
            state[k] = res[k]
    if res.get("activeAgentSessionId"):
        state["agentSessionId"] = res["activeAgentSessionId"]
    task = res.get("taskId") or request_id
    entry = {"kind": kind, "requestId": request_id, "taskId": task, "time": datetime.now().isoformat(timespec="seconds"),
             "status": res.get("status"), "outcome": res.get("outcome"), "lastMessage": res.get("lastMessage"), **(extra or {})}
    state.setdefault("tasks", []).append(entry)
    state["last_result"] = res
    save_state(project, state)
    print(f"状态已记录：{state_path(project)}")


def cmd_state(a, project, state):
    r = call("get_jianying_state", {"kind": KIND})
    res = r.get("result", r)
    if r.get("isError"):
        print(json.dumps(r, ensure_ascii=False, indent=2)[:2000])
        sys.exit(2)
    print(json.dumps(res, ensure_ascii=False, indent=2)[:3500])


def cmd_list(a, project, state):
    args = {"kind": "editor", "pageSize": a.page_size}
    if a.query:
        args["query"] = a.query
    r = call("list_projects", args)
    res = r.get("result", r)
    if r.get("isError") or not isinstance(res, dict):
        print(json.dumps(r, ensure_ascii=False, indent=2)[:2000])
        sys.exit(2)
    items = res.get("projects") or res.get("items") or res.get("data") or []
    print(f"共 {len(items)} 条" + ("（hasMore=true，未列全）" if res.get("hasMore") else ""))
    for it in items:
        print(f"  {it.get('project_id')}  {it.get('draft_name')}  {it.get('updated_at_iso') or ''}  kind={it.get('kind')}")
    if not items:
        print(json.dumps(res, ensure_ascii=False)[:1500])


def cmd_new(a, project, state):
    if state.get("projectId"):
        print(f"注意：该项目已绑定剪映工程 {state['projectName']}（{state['projectId']}）。已有工程请用 followup；确要重建请加 --force。")
        if not a.force:
            sys.exit(2)
        state["tasks"] = []
        state.pop("requestIdStem", None)  # 新工程要用全新编号 stem
    files = list(a.attachments or [])
    if a.slices_dir:
        files += sorted(str(p) for p in Path(a.slices_dir).glob("shot_*.mp4"))
    missing = [f for f in files if not Path(f).is_file()]
    if missing:
        raise SystemExit(f"素材不存在：{missing}")
    check_attachments(files)
    host_id = state.get("hostConversationId") or f"workbuddy-video-{datetime.now():%Y%m%d-%H%M%S}"
    request_id = a.request_id or next_request_id(state, "edit")
    args = {"kind": KIND, "requestId": request_id, "hostConversationId": host_id, "name": a.name,
            "prompt": read_prompt(a), "attachments": [{"path": str(Path(f).resolve()), "name": Path(f).name} for f in files]}
    print(f"提交新工程「{a.name}」，素材 {len(files)} 个，requestId={request_id}")
    r = call("create_and_submit_task", args, timeout=240)
    res = r.get("result", r)
    if r.get("isError") or not isinstance(res, dict):
        print(json.dumps(r, ensure_ascii=False, indent=2)[:2500])
        sys.exit(2)
    state["hostConversationId"] = host_id
    save_state(project, state)
    final = follow(res, a.timeout, res.get("taskId") or request_id)
    summarize(final)
    record(state, project, "new", request_id, final, {"attachments": [Path(f).name for f in files]})


def cmd_followup(a, project, state):
    pid = a.project_id or state.get("projectId")
    if not pid:
        raise SystemExit("这个项目还没有绑定剪映工程：先用 new 创建，或用 --project-id 指定")
    host_id = state.get("hostConversationId") or a.host_id
    # 剪映 Agent 会在失败/中断后继续往会话里写消息，导致 contextVersion 变化。
    # 续聊必须用 resumeBoundSession=true 恢复原绑定并回读最新上下文，
    # 否则 submit_task 会报 agent_context_changed（任务未提交）。
    ctx_args = {"kind": KIND, "projectId": pid, "resumeBoundSession": True}
    if host_id:
        ctx_args["hostConversationId"] = host_id
    c = call("get_agent_sessions", ctx_args, timeout=200)
    cres = c.get("result", c)
    if c.get("isError") or not isinstance(cres, dict) or not (cres.get("context") or {}).get("contextVersion"):
        print("取不到绑定会话的 contextVersion：" + json.dumps(c, ensure_ascii=False)[:1500])
        sys.exit(2)
    request_id = next_request_id(state, "edit")
    args = {"kind": KIND, "projectId": pid, "requestId": request_id, "contextVersion": cres["context"]["contextVersion"],
            "prompt": read_prompt(a)}
    if host_id:
        args["hostConversationId"] = host_id
    if cres.get("boundAgentSessionId"):
        args["agentSessionId"] = cres["boundAgentSessionId"]
    missing = [f for f in (a.attachments or []) if not Path(f).is_file()]
    if missing:
        raise SystemExit(f"素材不存在：{missing}")
    check_attachments(a.attachments or [])
    if a.attachments:
        args["attachments"] = [{"path": str(Path(f).resolve()), "name": Path(f).name} for f in a.attachments]
    print(f"向原会话提交补充要求 requestId={request_id}（contextVersion {args['contextVersion'][-12:]}）")
    r = call("submit_task", args, timeout=240)
    res = r.get("result", r)
    if r.get("isError") or not isinstance(res, dict):
        print(json.dumps(r, ensure_ascii=False, indent=2)[:2500])
        sys.exit(2)
    final = follow(res, a.timeout, res.get("taskId") or request_id)
    summarize(final)
    record(state, project, "followup", request_id, final)


def cmd_poll(a, project, state):
    task_id = a.task_id or (state.get("tasks") or [{}])[-1].get("taskId")
    if not task_id:
        raise SystemExit("没有可查询的任务：用 --task-id 指定")
    res = {"heartbeat": {"tool": "get_task", "arguments": {}}}
    final = follow(res, a.timeout, task_id)
    summarize(final)
    if project:
        save_state(project, {**state, "last_result": final})


def cmd_export(a, project, state):
    pid = a.project_id or state.get("projectId")
    if not pid:
        raise SystemExit("这个项目还没有绑定剪映工程：先用 new 创建，或用 --project-id 指定")
    out_dir = Path(a.dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{a.title}.mp4"
    if target.exists():
        # 剪映对已存在目标会静默追加 UUID 后缀，事后找文件容易拿错版本
        print(f"⚠ 目标已存在：{target} —— 剪映会自动追加 UUID 后缀另存新文件。"
              f"建议换一个不存在的 --title（如 final_竖版720P_v{len(state.get('tasks') or []) + 1}）。")
    request_id = next_request_id(state, "export")
    args = {"projectId": pid, "requestId": request_id, "confirmed": True, "title": a.title,
            "directory": str(out_dir.resolve()), "resolution": a.resolution, "format": a.format, "frameRate": a.fps}
    print(f"导出 {a.title}（{a.resolution}/{a.format}/{a.fps}fps）到 {out_dir}")
    r = call("export_video", args, timeout=240)
    res = r.get("result", r)
    if r.get("isError") or not isinstance(res, dict):
        print(json.dumps(r, ensure_ascii=False, indent=2)[:2500])
        sys.exit(2)
    final = follow(res, a.timeout)
    print("—— 导出结果 ——")
    print(f"status={final.get('status')}  phase={final.get('phase')}  progress={final.get('progress')}")
    for art in final.get("artifacts") or []:
        print(f"  [{art.get('status')}] {art.get('kind')}  {art.get('path')}  {art.get('bytes')} bytes")
    if final.get("videoPath"):
        p = Path(final["videoPath"])
        print(f"成片：{p}  （{p.stat().st_size if p.exists() else '文件不存在！'}）")
        if p.exists() and p.resolve() != target.resolve():
            print(f"⚠ 实际落盘路径与请求不同（剪映加了后缀）：以 {p.name} 为准做质检。")
    else:
        print("⚠ 回执没有 videoPath：去工程 exports 目录按 mtime 找最新导出，逐帧质检后才算数。")
    if final.get("openJianying", {}).get("markdown"):
        print("打开工程：" + final["openJianying"]["markdown"])
    if project:
        record(state, project, "export", request_id, final, {"videoPath": final.get("videoPath")})


def cmd_bind(a, project, state):
    """(Re)bind an existing 剪映 project to this video project when the state file is missing."""
    if project is None:
        raise SystemExit("请在项目文件夹内运行或用 --project 指定")
    for k, v in (("projectId", a.project_id), ("projectName", a.name), ("timelineId", a.timeline_id), ("hostConversationId", a.host_id)):
        if v:
            state[k] = v
    save_state(project, state)
    print(f"已绑定：{state.get('projectName')}  projectId={state['projectId']}  → {state_path(project)}")


def main() -> None:
    setup_stdout()
    p = argparse.ArgumentParser(description="剪映 MCP 流程：新建工程 / 补充要求 / 导出")
    p.add_argument("--project", help="项目文件夹（含 00_项目说明.md）；默认从当前目录向上找")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state")
    s = sub.add_parser("list")
    s.add_argument("--query", default="")
    s.add_argument("--page-size", type=int, default=20)
    s = sub.add_parser("new")
    s.add_argument("--name", required=True, help="剪映工程名，建议与项目文件夹同名")
    s.add_argument("--slices-dir", default="", help="自动按文件名顺序附带该目录下的 shot_*.mp4")
    s.add_argument("--attachments", nargs="*", default=[], help="素材路径，顺序即时间线顺序")
    s.add_argument("--request-id", default="")
    s.add_argument("--force", action="store_true", help="项目已绑定工程时仍然新建")
    s = sub.add_parser("followup")
    s.add_argument("--project-id", default="")
    s.add_argument("--host-id", default="")
    s.add_argument("--attachments", nargs="*", default=[], help="本轮要插入工程的本地素材（最多 10 个）")
    for name in ("new", "followup"):
        s = sub.choices[name]
        s.add_argument("--prompt-file", default="")
        s.add_argument("--prompt", default="")
        s.add_argument("--prompt-stdin", action="store_true")
        s.add_argument("--timeout", type=int, default=420, help="等待上限秒数（WorkBuddy 单条命令上限 600s）")
    s = sub.add_parser("bind", help="把已有剪映工程绑定到本项目（state 文件丢失时用）")
    s.add_argument("--project-id", required=True)
    s.add_argument("--name", required=True)
    s.add_argument("--timeline-id", default="")
    s.add_argument("--host-id", default="", help="创建该工程时的 hostConversationId（有则填，续聊需要）")
    s = sub.add_parser("poll")
    s.add_argument("--task-id", default="")
    s.add_argument("--timeout", type=int, default=420)
    s = sub.add_parser("export")
    s.add_argument("--dir", required=True, help="输出文件夹，如 07_交付")
    s.add_argument("--title", required=True, help="文件名（不含扩展名）")
    s.add_argument("--resolution", default="1080P")
    s.add_argument("--format", default="MP4")
    s.add_argument("--fps", type=float, default=24)
    s.add_argument("--project-id", default="")
    s.add_argument("--timeout", type=int, default=420)
    a = p.parse_args()

    project = Path(a.project) if a.project else None
    if project is None:
        try:
            project = find_project()
        except SystemExit:
            if a.cmd in ("new", "followup", "export"):
                print("提示：当前目录不是视频项目文件夹，本次操作不会记录到 jianying_state.json")
    if project and not a.project:
        print(f"项目：{project}")
    state = load_state(project) if project else {"tasks": []}
    {"state": cmd_state, "list": cmd_list, "new": cmd_new, "followup": cmd_followup, "bind": cmd_bind,
     "poll": cmd_poll, "export": cmd_export}[a.cmd](a, project, state)


if __name__ == "__main__":
    main()
