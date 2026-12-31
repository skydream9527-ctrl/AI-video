"""只试跑《最后一条》。支持本地 AI 审阅和中断续跑，渲染后保留最终验收。"""

import argparse
import json
import os
import sys
from pathlib import Path

import scaffold_standalone as draft

import bridge
import editing
import fact_review
import flow
import frames
import ownership
import production_guard
import render_ffmpeg
import review_board
import state
import visual_review
from orchestrator import SHOTS, read
from review_tools import ensure_open

EPISODE = "ep_02"
TITLE = "最后一条"


def show_board(root, item, pending, name):
    output = root / "_review"
    output.mkdir(exist_ok=True)
    page = output / f"{name}.html"
    cards = [review_board.card(root.parent, item, root, sid, {}, False, kinds=kinds)
             for sid, kinds in pending.items()]
    template = (draft.ROOT / "pipeline/review_board.html").read_text(encoding="utf-8")
    title = "逐镜选首帧" if name == "frames" else "核对原片与变速片"
    intro = f"<h2>《最后一条》 · {title}</h2><p>完成后点“导出决定”，将下载的 JSON 文件路径粘贴到运行窗口。</p>"
    page.write_text(template.replace("<!-- CARDS -->", intro + "".join(cards)), encoding="utf-8")
    print(f"\n{title}　{page}", flush=True)
    if sys.platform == "win32" and sys.stdin.isatty():
        try:
            os.startfile(str(page))
        except OSError:
            print("请手动打开上面的审阅页。")
    return page


def review(root, item, pending, name):
    while pending:
        show_board(root, item, pending, name)
        path = input("点“导出决定”，粘贴所下载 JSON 的完整路径并回车，直接回车暂停 > ").strip().strip('"\'')
        if not path:
            raise EOFError
        try:
            request = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            if (not isinstance(request, dict) or request.get("schema") != review_board.SCHEMA
                    or not isinstance(request.get("rows"), list) or not request["rows"]):
                raise ValueError("请选择审阅页刚导出的 JSON")
        except (OSError, ValueError) as exc:
            print(exc)
            continue
        for row in request["rows"]:
            try:
                sid, kind = row["shot"], row["kind"]
                if kind not in pending.get(sid, ()):
                    raise ValueError("此项不在当前待审清单中")
                review_board.record_locked(root.parent, item, root, row)
            except (ValueError, KeyError, TypeError, StopIteration) as exc:
                print(f"未写入 {exc}，请核对当前审阅页。")
                continue
            if row["decision"] == "fail":
                raise SystemExit(f"{sid} 已退回，停止剪辑。请按复核意见修复后再运行。")
            pending[sid].remove(kind)
            if not pending[sid]:
                del pending[sid]


def run(root, doc, *, auto=False):
    ensure_open(root)
    ownership.check(root)
    new_project = not root.exists()
    if new_project:
        if bridge.check(start_comfy=auto):
            raise SystemExit("自检未通过，请按上方提示检查依赖。")
        root.parent.mkdir(parents=True, exist_ok=True)
        draft.stage(root.parent, [doc])
    elif not (root / SHOTS).is_file():
        raise SystemExit(f"工作目录不完整，保留现有文件，请检查 {root}")
    data = read(root / SHOTS)
    editing.check_compilation(root, data)
    ep = read(root / "episode.json")
    if (ep.get("episode_id") != EPISODE or ep.get("title") != TITLE or ep.get("idea_id") != doc["idea_id"]
            or not data["shots"] or any(not s.get("visual_check") or not s.get("h3_prompt")
                                       or s.get("broll") for s in data["shots"])):
        raise ValueError("请核对第二版剧本与 H3 动作设置")
    if ownership.mount():
        ownership.claim(root)
    if auto:
        import ai_review
        print("自动模式，两次审阅都在本机完成，无需操作审阅页。", flush=True)
        ai_review.process(root, data, checked=new_project)
    else:
        manual(root, data, ep, new_project)
    result = render_ffmpeg.produce(root, reuse=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("exit_code"):
        raise SystemExit(result["exit_code"])
    print(f"请查看试片　{root / render_ffmpeg.RENDER / render_ffmpeg.FINAL}")


def manual(root, data, ep, new_project):
    item = {"id": EPISODE, "primary_selling_point": ep["primary_selling_point"]}
    book = state.load(root / "state.json", root.name)
    missing = {sid: {"pick"} for sid, _, _, _, _, folder in frames.jobs(root)
               if not frames.ready(root, sid, folder, native=True)}
    if missing or not all(flow.shot_progress(root, data, book, i)[1] for i in range(1, len(data["shots"]) + 1)):
        if not new_project and bridge.check():
            raise SystemExit("请按自检提示修复后再运行。")
        if missing:
            with production_guard.gpu():
                frames.candidates(root, list(missing), n=3)
            review(root, item, missing, "frames")
        print("开始 MiniMax H3 图生视频、原声听写、变速和复听。", flush=True)
        with production_guard.gpu():
            bridge.run_project(str(root / SHOTS), None, 5400, True, None, False, 2, "small", "cpu")
        book = state.load(root / "state.json", root.name)
    ids = {s["id"] for s in data["shots"]}
    report = visual_review.summary(root, data, book, ids)
    if report["visual_failed"]:
        raise ValueError(f"已退回镜头，请先修复并复核 {report['visual_failed']}")
    pending = {sid: {"visual"} for sid in report["visual_pending"]}
    for i, shot in enumerate(data["shots"], 1):
        if fact_review.inspect(root, shot, i, data)["pending"]:
            pending.setdefault(shot["id"], set()).add("facts")
    review(root, item, pending, "clips")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto", action="store_true", help="复用或启动 ComfyUI，本地 AI 选帧和审片，通过后自动剪辑")
    parser.add_argument("--preview", action="store_true", help="只在临时目录编译本集，不提交 GPU 任务")
    args = parser.parse_args()
    doc = next(d for d in draft.scripts() if d["episode_id"] == EPISODE and d["title"] == TITLE)
    if args.preview:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            print(json.dumps(draft.stage(Path(tmp), [doc]), ensure_ascii=False, indent=2))
        return
    root = draft.OUT_PARENT / f"{EPISODE}_{TITLE}"
    print(f"《{TITLE}》　{root}", flush=True)
    with production_guard.episode(root):
        run(root, doc, auto=args.auto)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\n已暂停，再次执行同一条指令即可继续。")
        sys.exit(6)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
