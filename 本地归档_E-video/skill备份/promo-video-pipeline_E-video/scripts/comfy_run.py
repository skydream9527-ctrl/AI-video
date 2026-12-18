"""Run ComfyUI workflows through the local HTTP API with async submit + polling.

Why not comfy-mcp run_workflow(wait=true): comfy-cli gives up after ~110 s of server silence,
so any clip longer than 2 minutes "fails" on the client while the server finishes normally.
This script submits, polls /history, then copies the outputs into the project folder.

Usage (ComfyUI must be running: open the ComfyUI window in Comfy Desktop first):
  python comfy_run.py status                         # server + GPU reachability
  python comfy_run.py queue                          # running / pending prompts
  python comfy_run.py stage <files...>               # copy keyframes into the ComfyUI input folder
  python comfy_run.py run <wf.json> [wf2.json ...] --out <文件夹> [--timeout 3600] [--result-json 文件]
  python comfy_run.py wait <prompt_id> --out <文件夹>
  python comfy_run.py collect <prompt_id> --out <文件夹>

Output files are copied from the ComfyUI output folder to --out and the "_00001_" counter is
stripped (shot_01_00001_.png -> shot_01.png) unless --keep-names is given.
Exit codes: 0 ok, 1 server unreachable, 2 workflow rejected by validation, 3 execution error, 4 timeout.
"""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import http_json, load_config, setup_stdout  # noqa: E402

CLIENT_ID = "promo-video-pipeline"
COUNTER = re.compile(r"_\d{5}_")  # ComfyUI appends _00001_ to every saved file


def api(cfg):
    return cfg["comfy_url"].rstrip("/")


def reach(cfg):
    try:
        return http_json(api(cfg) + "/system_stats", timeout=10)
    except Exception as e:  # noqa: BLE001
        print(f"ComfyUI 未运行或无法连接（{api(cfg)}）：{e}\n→ 请先在 Comfy Desktop 里打开 ComfyUI 窗口，再重试。")
        sys.exit(1)


def collect(history_entry: dict, out_dir: Path, keep_names: bool, cfg) -> list:
    files = []
    for node_out in (history_entry.get("outputs") or {}).values():
        for key in ("images", "gifs", "videos", "audio"):
            for item in node_out.get(key) or []:
                src = Path(cfg["comfy_output_dir"]) / item.get("subfolder", "") / item["filename"]
                if not src.is_file():
                    continue
                if out_dir:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    name = src.name if keep_names else COUNTER.sub("", src.name)
                    dst, n = out_dir / name, 1
                    while dst.exists():
                        # 先比大小（ cheap），不同必是不同文件；大小相同再比内容，
                        # 避免每次收片都把几十 MB 的视频整文件读两遍。
                        if dst.stat().st_size == src.stat().st_size and dst.read_bytes() == src.read_bytes():
                            break
                        dst = out_dir / f"{Path(name).stem}_{n}{Path(name).suffix}"
                        n += 1
                    shutil.copy2(src, dst)
                else:
                    dst = src
                files.append(str(dst))
    return files


def submit(wf_path: Path, cfg) -> str:
    graph = json.loads(wf_path.read_text(encoding="utf-8"))
    res = http_json(api(cfg) + "/prompt", {"prompt": graph, "client_id": CLIENT_ID}, timeout=60)
    if res.get("error") or res.get("node_errors"):
        print(f"工作流被拒绝：{wf_path.name}")
        err = res.get("error") or {}
        print("  " + json.dumps({k: v for k, v in err.items() if k in ("type", "message", "details")}, ensure_ascii=False))
        for node_id, ne in (res.get("node_errors") or {}).items():
            for e in ne.get("errors", []):
                print(f"  节点 {node_id} ({ne.get('class_type')}): {e.get('message')} {e.get('details', '')}")
            for w in ne.get("warnings", []):
                print(f"  [警告] 节点 {node_id} ({ne.get('class_type')}): {w.get('message')}")
        sys.exit(2)
    return res["prompt_id"]


def wait(prompt_id: str, timeout: int, poll: float, cfg, label: str = ""):
    t0 = time.time()
    next_note = 0
    net_errors = 0
    while True:
        try:
            entry = http_json(api(cfg) + f"/history/{prompt_id}", timeout=30).get(prompt_id)
            net_errors = 0
        except Exception as e:  # noqa: BLE001
            # 轮询期的瞬时网络错误不该杀掉整个批次：服务端任务仍在跑。
            # 连续失败 12 次（约 1 分钟）才判定服务掉线。
            net_errors += 1
            print(f"[{label}{int(time.time() - t0)}s] 轮询失败（{net_errors}/12）：{e}", flush=True)
            if net_errors >= 12:
                print(f"ComfyUI 连续无响应，停止等待。任务可能仍在服务端：恢复后用 wait {prompt_id} 续等。")
                sys.exit(1)
            time.sleep(max(poll, 5))
            continue
        if entry:
            print(f"[{label}{int(time.time() - t0)}s] 完成")
            return entry
        if time.time() - t0 > timeout:
            print(f"[{label}{int(time.time() - t0)}s] 等待超时（任务可能仍在服务端运行；用 wait {prompt_id} 继续等）")
            sys.exit(4)
        if time.time() - t0 >= next_note:
            print(f"[{label}{int(time.time() - t0)}s] 运行中…", flush=True)
            next_note = time.time() - t0 + 30
        time.sleep(poll)


def execution_error(entry: dict):
    """Return the error messages list when the prompt failed, else None."""
    st = entry.get("status") or {}
    if st.get("status_str") == "error":
        return st.get("messages", [])
    return None


def report(entry: dict) -> None:
    msgs = execution_error(entry)
    if msgs is not None:
        print("执行出错：")
        for m in msgs:
            print("  " + json.dumps(m, ensure_ascii=False)[:1500])
        sys.exit(3)


def main() -> None:
    setup_stdout()
    p = argparse.ArgumentParser(description="Run ComfyUI workflows asynchronously")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("queue")
    s = sub.add_parser("stage", help="把文件复制到 ComfyUI input 目录")
    s.add_argument("files", nargs="+")
    for name in ("run", "wait", "collect"):
        s = sub.add_parser(name)
        if name == "run":
            s.add_argument("workflows", nargs="+")
        else:
            s.add_argument("prompt_id")
        s.add_argument("--out", default="", help="复制输出到这个文件夹（留空则只列出原路径）")
        s.add_argument("--keep-names", action="store_true", help="保留 _00001_ 计数后缀")
        s.add_argument("--timeout", type=int, default=3600)
        s.add_argument("--poll", type=float, default=5)
        s.add_argument("--result-json", default="", help="把结果 JSON 写到文件（后台运行时便于事后查看；每镜完成即增量写入）")
        s.add_argument("--continue-on-error", action="store_true",
                       help="run 批量时单镜失败不中断后续镜头，失败记入 result-json，最后汇总并以非零码退出")
    a = p.parse_args()
    cfg = load_config()
    reach(cfg)

    if a.cmd == "status":
        st = http_json(api(cfg) + "/system_stats")
        dev = (st.get("devices") or [{}])[0]
        print(json.dumps({"comfyui": (st.get("system") or {}).get("comfyui_version"),
                          "device": dev.get("name"), "vram_free_gb": round(dev.get("vram_free", 0) / 2**30, 1),
                          "url": api(cfg)}, ensure_ascii=False, indent=2))
        return
    if a.cmd == "queue":
        q = http_json(api(cfg) + "/queue")
        print(json.dumps({"running": len(q.get("queue_running", [])), "pending": len(q.get("queue_pending", []))}, ensure_ascii=False))
        return
    if a.cmd == "stage":
        dst_dir = Path(cfg["comfy_input_dir"])
        if not dst_dir.is_dir():
            raise SystemExit(f"ComfyUI input 目录不存在：{dst_dir}（检查 machine_config.json 的 comfy_input_dir）")
        for f in a.files:
            src = Path(f)
            if not src.is_file():
                raise SystemExit(f"文件不存在：{src}")
            shutil.copy2(src, dst_dir / src.name)
            print(f"已放入 input：{src.name}")
        return

    out_dir = Path(a.out) if a.out else None
    results = []
    if a.cmd in ("wait", "collect"):
        entries = http_json(api(cfg) + f"/history/{a.prompt_id}", timeout=30)
        entry = entries.get(a.prompt_id)
        if not entry:
            raise SystemExit("history 里还没有这个 prompt_id（任务未完成或 ID 不对）")
        report(entry)
        files = collect(entry, out_dir, a.keep_names, cfg)
        print(json.dumps({"prompt_id": a.prompt_id, "files": files}, ensure_ascii=False, indent=2))
        return

    def flush_results():
        if a.result_json:
            p = Path(a.result_json)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    failed = []
    for wf in a.workflows:
        wf_path = Path(wf)
        label = wf_path.stem.replace("_api", "") + " "
        try:
            prompt_id = submit(wf_path, cfg)
        except SystemExit:
            if not a.continue_on_error:
                flush_results()
                raise
            failed.append(wf_path.name)
            results.append({"workflow": wf_path.name, "error": "validation rejected"})
            flush_results()
            continue
        print(f"已提交 {wf_path.name}  prompt_id={prompt_id}")
        entry = wait(prompt_id, a.timeout, a.poll, cfg, label)
        msgs = execution_error(entry)
        if msgs is not None:
            print(f"{wf_path.name} 执行出错：")
            for m in msgs:
                print("  " + json.dumps(m, ensure_ascii=False)[:1500])
            results.append({"workflow": wf_path.name, "prompt_id": prompt_id, "error": msgs})
            flush_results()
            if not a.continue_on_error:
                sys.exit(3)
            failed.append(wf_path.name)
            continue
        files = collect(entry, out_dir, a.keep_names, cfg)
        print(json.dumps({"workflow": wf_path.name, "prompt_id": prompt_id, "files": files}, ensure_ascii=False, indent=2))
        results.append({"workflow": wf_path.name, "prompt_id": prompt_id, "files": files})
        flush_results()  # 每镜完成即落盘：中途被杀/超时也能事后 collect
    if failed:
        print(f"失败 {len(failed)} 个：{', '.join(failed)}（其余已完成；重跑只提交失败镜头）")
        sys.exit(3)


if __name__ == "__main__":
    main()
