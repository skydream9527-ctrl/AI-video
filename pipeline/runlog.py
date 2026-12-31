#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""结构化运行记录：每次 run-project 落一份 run.json + console.log，供 Mac 端 Review。

设计目标：
  * 多台 Windows（4090D / 3080）各自实跑后，记录必须能分清是哪台机器、哪个 commit 跑的；
  * run.json 记「事实」（机器 / GPU / commit / 逐段 seed / verdict / 耗时），
    手写试跑记录.md 记「结论与经验」，两者互补不替代；
  * console.log 留住完整 stdout，失败复盘不用重跑；
  * 全程只用标准库，Mac 上可单测（不需要 ComfyUI / 剪映 / ffmpeg / 显卡）。

产物位置：<项目>/05_ComfyUI工作流/runs/YYYYMMDD_HHMMSS_<机器ID>/
  run.json     结构化记录（本模块核心产物，进 git）
  console.log  完整控制台输出（进 git，纯文本）

机器 ID：环境变量 AIVIDEO_MACHINE_ID 优先（建议在每台 Windows 上设为 WIN-4090D / WIN-3080），
缺省退回 hostname。环境变量设置方法见 docs/机器与分工.md。
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


def machine_id() -> str:
    """AIVIDEO_MACHINE_ID 优先，缺省 hostname；清理掉不适合做目录名的字符。"""
    raw = os.environ.get("AIVIDEO_MACHINE_ID", "").strip() or platform.node() or "unknown"
    return re.sub(r'[\\/:*?"<>|\s]+', "-", raw)


def gpu_name() -> str | None:
    """nvidia-smi 取第一块显卡名；无显卡 / 无驱动（如 Mac）返回 None，不报错。"""
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=8,
        )
        if r.returncode == 0:
            return r.stdout.strip().splitlines()[0].strip() or None
    except Exception:
        pass
    return None


def git_commit(repo_root: Path) -> str | None:
    """当前 HEAD 短 hash；不在 git 仓库或 git 不可用时返回 None。"""
    try:
        r = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=8,
        )
        if r.returncode == 0:
            return r.stdout.strip() or None
    except Exception:
        pass
    return None


class Tee:
    """stdout 分身：一边照常打印，一边写入 console.log。"""

    def __init__(self, stream, log_file):
        self._stream = stream
        self._log = log_file

    def write(self, text):
        self._stream.write(text)
        self._log.write(text)
        self._log.flush()

    def flush(self):
        self._stream.flush()
        self._log.flush()

    # reconfigure 等属性透传，避免第三方代码访问 sys.stdout.xxx 时报错
    def __getattr__(self, name):
        return getattr(self._stream, name)


class RunLogger:
    """一次 run-project 的运行记录器。

    用法（bridge.run_project 内）：
        logger = RunLogger(shots_path, args={...})
        with logger.capture():          # stdout 同时进 console.log
            ... 业务循环，logger.record_shot(...) ...
        logger.finish("success")        # 任何路径都要走到（含 SystemExit）
    """

    def __init__(self, shots_path: Path, args: dict | None = None,
                 repo_root: Path | None = None):
        self.shots_path = Path(shots_path).resolve()
        started = datetime.now()
        self.machine = machine_id()
        self.run_id = started.strftime("%Y%m%d_%H%M%S") + "_" + self.machine
        # runs/ 与 shots.json 同层（05_ComfyUI工作流/runs/）
        self.run_dir = self.shots_path.parent / "runs" / self.run_id
        if self.run_dir.exists():
            self.run_id = started.strftime("%Y%m%d_%H%M%S_%f") + "_" + self.machine
            self.run_dir = self.run_dir.with_name(self.run_id)
        self.run_dir.mkdir(parents=True, exist_ok=False)
        self._started_monotonic = time.monotonic()
        self._log_file = (self.run_dir / "console.log").open("w", encoding="utf-8")
        self._old_stdout = None
        self.data: dict = {
            "run_id": self.run_id,
            "machine": self.machine,
            "hostname": platform.node(),
            "platform": f"{platform.system()} {platform.release()}",
            "gpu": gpu_name(),
            "commit": git_commit(repo_root or self._find_repo_root()),
            "started_at": started.isoformat(timespec="seconds"),
            "shots_path": str(self.shots_path),
            "args": args or {},
            "shots": [],
            "speedup": [],
            "status": "running",
        }

    def _find_repo_root(self) -> Path:
        """shots.json 在 <repo>/视频项目/00X/05_ComfyUI工作流/ 下，向上找 .git。"""
        for p in [self.shots_path.parent, *self.shots_path.parents]:
            if (p / ".git").exists():
                return p
        return self.shots_path.parent

    # ---------- stdout 捕获 ----------

    def capture(self):
        logger = self

        class _Capture:
            def __enter__(self):
                logger._old_stdout = sys.stdout
                sys.stdout = Tee(logger._old_stdout, logger._log_file)
                return logger

            def __exit__(self, *exc):
                sys.stdout = logger._old_stdout
                return False

        return _Capture()

    # ---------- 事实记录 ----------

    def record_shot(self, shot_id: str, attempt: int, seed: int,
                    result: dict | None = None, prompt_id: str | None = None,
                    note: str | None = None, generation_sec: float | None = None) -> None:
        """每段每次生成（含重出）记一条；result 为 qa_shot.run 的返回。"""
        entry: dict = {"id": shot_id, "attempt": attempt + 1, "seed": seed}
        if generation_sec is not None:
            entry["generation_sec"] = generation_sec
        if prompt_id:
            entry["prompt_id"] = prompt_id
        if note:
            entry["note"] = note
        if result:
            for key in ("engine", "asr_sec", "runtime", "asr_profile", "timing_fallbacks", "fact_issues", "poll_sec", "download_sec", "encode_sec"):
                if key in result:
                    entry[key] = result[key]
            entry["verdict"] = result.get("verdict")
            entry["reasons"] = result.get("reasons") or []
            if result.get("duration") is not None:
                entry["duration"] = result["duration"]
        self.data["shots"].append(entry)

    def record_skip(self, shot_id: str, reason: str) -> None:
        self.data["shots"].append({"id": shot_id, "skipped": True, "note": reason})

    def record_speedup(self, shot_id: str, fast_name: str, factor: float,
                       result: dict | None = None, skipped: bool = False) -> None:
        entry: dict = {"id": shot_id, "fast": fast_name, "factor": factor}
        if skipped:
            entry["skipped"] = True
        if result:
            for key in ("asr_sec", "runtime", "asr_profile", "timing_fallbacks", "fact_issues", "poll_sec", "download_sec", "encode_sec"):
                if key in result:
                    entry[key] = result[key]
            entry["verdict"] = result.get("verdict")
            if result.get("duration") is not None:
                entry["duration"] = result["duration"]
        self.data["speedup"].append(entry)

    # ---------- 收尾 ----------

    def finish(self, status: str, error: str | None = None) -> Path:
        """写 run.json 并关闭 console.log；status: success / partial（部分镜头未完成）/ failed / interrupted。"""
        self.data["status"] = status
        self.data["finished_at"] = datetime.now().isoformat(timespec="seconds")
        self.data["elapsed_sec"] = round(time.monotonic() - self._started_monotonic, 1)
        if error:
            self.data["error"] = error
        out = self.run_dir / "run.json"
        out.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        if not self._log_file.closed:
            self._log_file.close()
        return out
