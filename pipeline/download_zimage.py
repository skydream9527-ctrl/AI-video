#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Z-Image-Turbo ComfyUI 三件套下载器（纯标准库）。

为什么需要它：
  storyboard.py --backend comfy 生成的 T2I 工作流固定引用以下三个权重
  （主模型 int8、文本编码器 fp8 量化版；BF16 版合计约 19 GiB，在 32GB 内存的
  机器上会耗尽系统提交内存），本脚本负责一次性拉齐并落对目录：
    diffusion_models/z_image_turbo_int8_convrot.safetensors  (约 5.8 GiB)
    text_encoders/qwen_3_4b_fp8_mixed.safetensors             (约 5.2 GiB)
    vae/ae.safetensors                                        (约 320 MiB)

能力：
  - 多线程分段：ModelScope CDN 按单连接限速（实测单连接约 125 KiB/s），
    6 个并行 Range 连接直连可达 20~46 MiB/s，大文件提速数百倍
  - 直连优先：默认绕过系统代理（本机 Clash 类代理会把 ModelScope CDN 速度
    压到百 KiB 级），确需代理可用 --proxy 显式指定
  - 双源回退：主源 ModelScope（国内，实测支持 206 断点续传），备用 hf-mirror
  - 断点续传：每个分段独立 .partNN 分片，中断后重跑同一命令自动补齐
  - 完整性：合并后校验字节数；--checksum 额外校验 ModelScope 官方 SHA256
  - 安全：每次重试都重新请求原始 resolve 地址，避免 CDN 签名 URL 过期
  - 纯标准库，无额外依赖，Python 3.10+

用法：
  python pipeline/download_zimage.py --dry-run            # 只看计划不下载
  python pipeline/download_zimage.py                      # 下载全部三件套（6 线程）
  python pipeline/download_zimage.py --only vae           # 只下某一个：unet/clip/vae
  python pipeline/download_zimage.py --checksum           # 合并后做 SHA256 校验
  python pipeline/download_zimage.py --force --only unet  # 强制重下
  python pipeline/download_zimage.py --proxy http://127.0.0.1:7897  # 显式走代理
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

# 本机 Comfy-Desktop 的共享模型目录（可用 --models-root 或环境变量 COMFYUI_MODELS 覆盖）
DEFAULT_MODELS_ROOT = r"C:\Users\123\AppData\Local\Comfy-Desktop\ComfyUI-Shared\models"

# 顺序即回退顺序：ModelScope 国内主源 -> hf-mirror 备用（备用站可能 429，会自动重试）
SOURCES = [
    ("modelscope",
     "https://modelscope.cn/models/Comfy-Org/z_image_turbo/resolve/master/{path}"),
    ("hf-mirror",
     "https://hf-mirror.com/Comfy-Org/z_image_turbo/resolve/main/{path}"),
]

# 体积与 SHA256 取自 ModelScope 仓库文件 API（2026-12-16 实测），与 storyboard.py 引用对齐
FILES = [
    {
        "key": "unet",
        "name": "z_image_turbo_int8_convrot.safetensors",
        "subdir": "diffusion_models",
        "repo_path": "split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors",
        "size": 6_201_001_296,
        "sha256": "be517ebd47c912a5626a588e1aeea43e6be4a43c0cdcd2b48a2a780d9f358635",
    },
    {
        "key": "clip",
        "name": "qwen_3_4b_fp8_mixed.safetensors",
        "subdir": "text_encoders",
        "repo_path": "split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors",
        "size": 5_631_994_051,
        "sha256": "72450b19758172c5a7273cf7de729d1c17e7f434a104a00167624cba94f68f15",
    },
    {
        "key": "vae",
        "name": "ae.safetensors",
        "subdir": "vae",
        "repo_path": "split_files/vae/ae.safetensors",
        "size": 335_304_388,
        "sha256": "afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38",
    },
]

CHUNK = 1 << 20            # 每次读 1 MiB
SOCKET_TIMEOUT = 60        # 单次网络操作超时（秒），卡住即触发断点重试
MAX_ATTEMPTS_PER_SOURCE = 4
RETRY_BACKOFF = (5, 10, 20, 40)
DISK_MARGIN = 1 << 30      # 磁盘余量红线 1 GiB
DEFAULT_WORKERS = 6
MIN_SEGMENT = 256 << 20    # 单分段目标不小于 256 MiB
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) zimage-downloader/1.0"

# 默认绕过系统代理：urllib 会自动读取 WinINET 代理设置，实测经本机代理访问
# ModelScope CDN 被压到百 KiB 级，直连可达数十 MiB/s。--proxy 可重建此 opener。
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def human(n: float) -> str:
    f = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if f < 1024 or unit == "TiB":
            return f"{f:.2f} {unit}" if unit != "B" else f"{int(f)} B"
        f /= 1024
    return f"{f:.2f} TiB"


def eta(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}h{m:02d}m{s:02d}s" if h else f"{m:d}m{s:02d}s"


def split_segments(total: int, workers: int) -> list[tuple[int, int]]:
    """把 [0, total) 切成若干闭区间分段，段数取 workers 与文件体积允许的较小值。"""
    n = max(1, min(workers, (total + MIN_SEGMENT - 1) // MIN_SEGMENT))
    step = total // n
    ranges = []
    start = 0
    for i in range(n):
        end = total - 1 if i == n - 1 else start + step - 1
        ranges.append((start, end))
        start = end + 1
    return ranges


class Progress:
    """线程安全的聚合进度。"""

    def __init__(self, total: int, initial: int):
        self.total = total
        self.initial = initial
        self.done = initial
        self.started = time.time()
        self.lock = threading.Lock()

    def add(self, n: int) -> None:
        with self.lock:
            self.done += n

    def snapshot(self) -> tuple[int, float, float]:
        with self.lock:
            elapsed = time.time() - self.started
            # 速度只统计本次会话新下载的字节，不含断点前已存在的分片
            speed = (self.done - self.initial) / elapsed if elapsed > 0 else 0.0
            return self.done, speed, elapsed


def print_line(msg: str) -> None:
    sys.stdout.write("\r" + msg.ljust(96) + "\r")
    sys.stdout.flush()


def sha256_file(path: Path, expected_size: int) -> str:
    h = hashlib.sha256()
    done = 0
    last = 0.0
    with path.open("rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            h.update(block)
            done += len(block)
            now = time.time()
            if now - last >= 0.5:
                print_line(f"[checksum] {done * 100 // expected_size:3d}%  "
                           f"{human(done)}/{human(expected_size)}")
                last = now
    sys.stdout.write("\n")
    return h.hexdigest()


def fetch_segment(url: str, seg_path: Path, seg_start: int, seg_end: int,
                  progress: Progress) -> None:
    """下载单个分段到独立文件，支持自身断点续传；失败抛异常交由上层换源。"""
    expected_len = seg_end - seg_start + 1
    have = seg_path.stat().st_size if seg_path.exists() else 0
    if have > expected_len:
        seg_path.unlink()
        have = 0
    if have == expected_len:
        return

    while have < expected_len:
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Range": f"bytes={seg_start + have}-{seg_end}",
        })
        resp = OPENER.open(req, timeout=SOCKET_TIMEOUT)
        try:
            if resp.status != 206:
                raise RuntimeError(f"源站未返回 206（实际 {resp.status}），无法保证分段边界")
            with seg_path.open("ab") as out:
                while have < expected_len:
                    block = resp.read(min(CHUNK, expected_len - have))
                    if not block:
                        break
                    out.write(block)
                    have += len(block)
                    progress.add(len(block))
        finally:
            resp.close()
        if have < expected_len:
            raise RuntimeError(f"连接提前结束，分段完成 {human(have)}/{human(expected_len)}")


def download_one(item: dict, models_root: Path, workers: int,
                 checksum: bool, force: bool, *, sources=None) -> str:
    """返回状态：skipped / downloaded / verified-skip。"""
    target_dir = models_root / item["subdir"]
    target = target_dir / item["name"]
    full_part = target.with_name(item["name"] + ".part_full")
    expected = item["size"]

    if target.exists():
        actual = target.stat().st_size
        if actual == expected and not force:
            if checksum:
                digest = sha256_file(target, expected)
                if digest != item["sha256"]:
                    raise SystemExit(
                        f"[fail] {target.name} 已存在但 SHA256 不符，"
                        f"请加 --force 重下。\n  实际 {digest}\n  期望 {item['sha256']}")
                print(f"[skip] {target} 完整且 SHA256 校验通过")
            else:
                print(f"[skip] {target} 已完整（{human(actual)}），如需哈希校验加 --checksum")
            return "verified-skip" if checksum else "skipped"
        if actual != expected and not force:
            raise SystemExit(
                f"[fail] {target} 已存在但体积不符（{human(actual)} != {human(expected)}），"
                f"确认重下请加 --force")

    target_dir.mkdir(parents=True, exist_ok=True)
    seg_ranges = split_segments(expected, workers)
    seg_paths = [target.with_name(f"{item['name']}.part{i:02d}")
                 for i in range(len(seg_ranges))]

    if force:
        for p in seg_paths + [full_part]:
            if p.exists():
                p.unlink()

    initial = sum(p.stat().st_size if p.exists() else 0 for p in seg_paths)
    free = shutil.disk_usage(target_dir).free
    if free < expected - initial + DISK_MARGIN:
        raise SystemExit(
            f"[fail] 磁盘空间不足：还需 {human(expected - initial)}，余量 {human(free)}")

    progress = Progress(expected, initial)
    errors: list[str] = []

    def worker(idx: int, seg_start: int, seg_end: int) -> None:
        seg_path = seg_paths[idx]
        last_err = ""
        for source_name, url_tpl in (SOURCES if sources is None else sources):
            url = url_tpl.format(path=item["repo_path"])
            for attempt in range(1, MAX_ATTEMPTS_PER_SOURCE + 1):
                try:
                    fetch_segment(url, seg_path, seg_start, seg_end, progress)
                    return
                except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout,
                        TimeoutError, ConnectionError, OSError, RuntimeError) as exc:
                    last_err = f"{source_name} 分段{idx} 第{attempt}次失败: {exc}"
                    if attempt < MAX_ATTEMPTS_PER_SOURCE:
                        time.sleep(RETRY_BACKOFF[attempt - 1])
                    else:
                        break
        errors.append(last_err)

    threads = [threading.Thread(target=worker, args=(i, s, e), daemon=True)
               for i, (s, e) in enumerate(seg_ranges)]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        done, speed, _ = progress.snapshot()
        remain = (expected - done) / speed if speed > 0 else 0
        print_line(f"[{item['key']}] {done * 100 // expected:3d}%  "
                   f"{human(done)}/{human(expected)}  {human(int(speed))}/s  "
                   f"ETA {eta(remain)}  分段x{len(seg_ranges)}")
        time.sleep(0.5)
    for t in threads:
        t.join()
    if errors:
        raise SystemExit(f"[fail] {item['name']} 分段下载失败，重跑本命令可续传：\n  "
                         + "\n  ".join(sorted(errors)))
    print()

    # 分段完整性复核
    for (s, e), p in zip(seg_ranges, seg_paths):
        want = e - s + 1
        if not p.exists() or p.stat().st_size != want:
            raise SystemExit(f"[fail] 分段 {p.name} 不完整，重跑本命令可续传")

    # 顺序合并（分段仍在，合并失败可重跑，不影响断点）
    with full_part.open("wb") as out:
        for p in seg_paths:
            with p.open("rb") as fh:
                shutil.copyfileobj(fh, out, CHUNK)
    if full_part.stat().st_size != expected:
        raise SystemExit(f"[fail] 合并后体积不符，重跑本命令可续传")
    os.replace(full_part, target)
    for p in seg_paths:
        p.unlink()
    print(f"[done] {target} ({human(expected)})")

    if checksum:
        digest = sha256_file(target, expected)
        if digest != item["sha256"]:
            raise SystemExit(
                f"[fail] {target.name} SHA256 不符，请加 --force 重下。\n"
                f"  实际 {digest}\n  期望 {item['sha256']}")
        print(f"[checksum] {target.name} SHA256 通过")
    return "downloaded"


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Z-Image-Turbo ComfyUI 三件套下载器（多线程分段 / 断点续传 / 双源回退）")
    parser.add_argument("--models-root",
                        default=os.environ.get("COMFYUI_MODELS", DEFAULT_MODELS_ROOT),
                        help=f"ComfyUI models 根目录，默认 {DEFAULT_MODELS_ROOT}")
    parser.add_argument("--only", choices=[f["key"] for f in FILES],
                        help="只下载指定组件：unet / clip / vae")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                        help=f"并行分段连接数，默认 {DEFAULT_WORKERS}")
    parser.add_argument("--proxy",
                        help="显式代理地址（如 http://127.0.0.1:7897）；默认绕过系统代理直连")
    parser.add_argument("--checksum", action="store_true",
                        help="合并后校验 ModelScope 官方 SHA256（约多花几分钟读盘）")
    parser.add_argument("--force", action="store_true",
                        help="目标文件已存在也强制重新下载")
    parser.add_argument("--dry-run", action="store_true",
                        help="只打印下载计划与磁盘空间，不发起任何下载")
    args = parser.parse_args()

    global OPENER
    if args.proxy:
        OPENER = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": args.proxy, "https": args.proxy}))
        print(f"[info] 使用显式代理 {args.proxy}")
    else:
        print("[info] 绕过系统代理直连（如需代理请加 --proxy）")

    models_root = Path(args.models_root)
    items = [f for f in FILES if (not args.only or f["key"] == args.only)]
    total = sum(f["size"] for f in items)

    print("== Z-Image-Turbo 下载计划 ==")
    print(f"模型根目录 : {models_root}")
    for f in items:
        segs = len(split_segments(f["size"], args.workers))
        print(f"  {f['key']:4s} {human(f['size']):>10s}  ->  "
              f"{f['subdir']}/{f['name']}  ({segs} 分段)")
    print(f"合计       : {human(total)}（{total} 字节）  并行连接 x{args.workers}")

    if args.dry_run:
        if models_root.exists():
            free = shutil.disk_usage(models_root).free
            print(f"磁盘余量   : {human(free)}（红线 {human(DISK_MARGIN)} + 待下载量）")
        else:
            print("磁盘余量   : 目录尚不存在，下载时会自动创建")
        print("dry-run 结束，未下载任何文件。")
        return 0

    results = []
    for item in items:
        results.append((item["name"],
                        download_one(item, models_root, args.workers, args.checksum, args.force)))

    print("\n== 交付清单 ==")
    for name, status in results:
        print(f"  [{status:>13s}] {name}")
    print("\n下一步：")
    print("  python pipeline/storyboard.py tasks <剧情卡.json> --backend comfy "
          "--images-dir <设定图目录>")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n[中断] 已保留 .partNN 分段，重跑同一命令即可续传。")
        raise SystemExit(130)
