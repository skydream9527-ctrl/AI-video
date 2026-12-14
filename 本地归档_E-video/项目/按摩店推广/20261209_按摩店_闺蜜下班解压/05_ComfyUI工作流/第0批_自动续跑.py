"""第 0 批自动续跑：等 ComfyUI 服务上线后，自动完成单镜试跑。

流程：轮询 8188 → 记录 GPU → shot_01 关键帧 → stage → 原生 720P 切片 → video_qa info。
产物：第0批_自动续跑.log / 第0批_状态.json / kf_b0.json / 试跑_720P.json
不负责看图判定：跑完后由 Agent 用 ViewImage 逐张检查，再决定批量用 0.9216 还是回退 0.522。
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

P = Path(r"E:/video/项目/按摩店推广/20261209_按摩店_闺蜜下班解压")
S = Path(r"C:/Users/Zz/.workbuddy/skills/promo-video-pipeline/scripts")
WF = P / "05_ComfyUI工作流"
LOG = WF / "第0批_自动续跑.log"
STATE = WF / "第0批_状态.json"
URL = "http://127.0.0.1:8188/system_stats"
WAIT_MINUTES = int(os.environ.get("AUTO_BATCH0_WAIT_MINUTES", "180"))
MAX_WAIT_SECONDS = WAIT_MINUTES * 60
POLL = 5


def log(msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_state(**kw) -> None:
    data = {"updated_at": datetime.now().isoformat(timespec="seconds"), **kw}
    STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def online() -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def cli(script: str, args: list, label: str, timeout: int = 2400):
    log(f"▶ 开始：{label}")
    cmd = [sys.executable, str(S / script), *[str(a) for a in args]]
    try:
        r = subprocess.run(cmd, cwd=P, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        log(f"✖ {label} 超时（{timeout}s）")
        return 124, ""
    out = (r.stdout or "")[-3000:]
    if r.returncode:
        out += "\n[stderr] " + (r.stderr or "")[-1500:]
    log(f"{label} 退出码={r.returncode}\n{out}")
    return r.returncode, r.stdout or ""


def main() -> None:
    LOG.write_text("", encoding="utf-8")
    write_state(phase="waiting_for_comfyui", done=False,
                note="等待用户在 Comfy Desktop 打开 ComfyUI 窗口并启动服务（8188）")
    log(f"第 0 批自动续跑已挂起，等待 ComfyUI 上线（最长 {MAX_WAIT_SECONDS // 60} 分钟）…")
    t0 = time.time()
    while not online():
        if time.time() - t0 > MAX_WAIT_SECONDS:
            log("等待超时，自动退出；未提交任何 GPU 任务。")
            write_state(phase="timeout", done=False, note=f"{WAIT_MINUTES} 分钟内 ComfyUI 未上线")
            return
        time.sleep(POLL)
    log("ComfyUI 已上线，等待 8 秒让服务/模型就绪…")
    time.sleep(8)
    write_state(phase="generating_keyframe", done=False)

    code, _ = cli("comfy_run.py", ["status"], "服务与显存状态", timeout=60)
    kf = P / "03_分镜" / "shot_01.png"
    code, _ = cli("comfy_run.py", [
        "run", WF / "wf_zimage_turbo_api.json", "--out", P / "03_分镜",
        "--result-json", WF / "kf_b0.json", "--timeout", "600"], "shot_01 关键帧")
    if code or not kf.is_file():
        log("✖ 关键帧未产出，停止。")
        write_state(phase="failed_keyframe", done=False, exit_code=code)
        return
    log(f"✔ 关键帧就位：{kf.name} ({kf.stat().st_size} bytes)")

    code, _ = cli("comfy_run.py", ["stage", kf], "首帧放入 ComfyUI input", timeout=120)
    if code:
        log("✖ stage 失败，停止。")
        write_state(phase="failed_stage", done=False, exit_code=code)
        return

    write_state(phase="generating_slice_720p", done=False)
    clip = P / "04_切片视频" / "shot_01.mp4"
    code, _ = cli("comfy_run.py", [
        "run", WF / "wf_minimax_h3_i2v_shot_01_api.json", "--out", P / "04_切片视频",
        "--result-json", WF / "试跑_720P.json", "--timeout", "2400"],
        "shot_01 原生 720P 切片（0.9216MP / 124 帧）", timeout=2700)
    if code or not clip.is_file():
        log("✖ 切片未产出（可能显存不足 OOM），停止。按计划回退 0.522MP 重新生成工作流。")
        write_state(phase="failed_slice_720p", done=False, exit_code=code,
                    note="显存不足或执行失败；Agent 需回退 0.522MP")
        return

    write_state(phase="qa", done=False)
    code, out = cli("video_qa.py", ["info", clip], "切片规格核验", timeout=180)
    log(f"✔ 第 0 批试跑完成：{clip.name} ({clip.stat().st_size} bytes)")
    write_state(phase="done_waiting_visual_check", done=True,
                keyframe=str(kf), clip=str(clip), qa_info=out[-1200:],
                note="已跑完，待 Agent 用 ViewImage 逐张看图判定档位")
    log("下一步：Agent 逐张看图（人数/服装/乱码字/构图）+ sheet 拼图，再决定批量档位。")


if __name__ == "__main__":
    main()
