#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Z-Image-Turbo ComfyUI 三件套下载器（纯标准库）。

为什么需要它：
  storyboard.py --backend comfy 生成的 T2I 工作流固定引用以下三个 BF16 权重，
  本机 ComfyUI 共享模型目录当前未安装，本脚本负责一次性拉齐并落对目录：
    diffusion_models/z_image_turbo_bf16.safetensors  (约 11.5 GiB)
    text_encoders/qwen_3_4b.safetensors              (约 7.5 GiB)
    vae/ae.safetensors                               (约 320 MiB)

能力：
  - 双源回退：主源 ModelScope（国内，实测支持 206 断点续传），备用 hf-mirror
  - 断点续传：中断后重跑同一命令即可，已下载的 .part 分片自动追加
  - 完整性：落盘后校验字节数；--checksum 额外校验 ModelScope 官方 SHA256
  - 安全：每次重试都重新请求原始 resolve 地址，避免 CDN 签名 URL 过期
  - 纯标准库，无额外依赖，Python 3.10+

用法：
  python pipeline/download_zimage.py --dry-run            # 只看计划不下载
  python pipeline/download_zimage.py                      # 下载全部三件套
  python pipeline/download_zimage.py --only vae           # 只下某一个：unet/clip/vae
  python pipeline/download_zimage.py --checksum           # 下载后做 SHA256 校验
  python pipeline/download_zimage.py --force --only unet  # 强制重下
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import socket
import sys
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

# 体积与 SHA256 取自 ModelScope 仓库文件 API（2026-12-14 实测），与 storyboard.py 引用对齐
FILES = [
    {
        "key": "unet",
        "name": "z_image_turbo_bf16.safetensors",
        "subdir": "diffusion_models",
        "repo_path": "split_files/diffusion_models/z_image_turbo_bf16.safetensors",
        "size": 12_309_866_400,
        "sha256": "2407613050b809ffdff18a4ac99af83ea6b95443ecebdf80e064a79c825574a6",
    },
    {
        "key": "clip",
        "name": "qwen_3_4b.safetensors",
        "subdir": "text_encoders",
        "repo_path": "split_files/text_encoders/qwen_3_4b.safetensors",
        "size": 8_044_982_048,
        "sha256": "6c671498573ac2f7a5501502ccce8d2b08ea6ca2f661c458e708f36b36edfc5a",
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
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) zimage-downloader/1.0"


def human(n: int) -> str:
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


def print_line(msg: str) -> None:
    sys.stdout.write("\r" + msg.ljust(90) + "\r")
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
                pct = done * 100 // expected_size
                print_line(f"[checksum] {pct:3d}%  {human(done)}/{human(expected_size)}")
                last = now
    sys.stdout.write("\n")
    return h.hexdigest()


def open_resolved(url: str, range_start: int | None):
    """每次都从原始 resolve 地址发起请求，跟随跳转拿到带新鲜签名的 CDN 地址。"""
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if range_start:
        headers["Range"] = f"bytes={range_start}-"
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=SOCKET_TIMEOUT)


def remote_total(resp, expected: int) -> int:
    """从 Content-Range 解析远端文件总大小，拿不到则信任清单值。"""
    content_range = resp.headers.get("Content-Range")
    if content_range and "/" in content_range:
        total = content_range.rsplit("/", 1)[1]
        if total.isdigit():
            return int(total)
    return expected


def download_one(item: dict, models_root: Path, checksum: bool, force: bool) -> str:
    """返回状态：skipped / downloaded / verified-skip。"""
    target_dir = models_root / item["subdir"]
    target = target_dir / item["name"]
    part = target.with_name(item["name"] + ".part")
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
    if force and part.exists() and part.stat().st_size >= expected:
        part.unlink()

    have = part.stat().st_size if part.exists() else 0
    if have > expected:
        print(f"[warn] {part.name} 分片大于清单体积，丢弃重下")
        part.unlink()
        have = 0

    last_err = "所有下载源均失败"
    session_started = time.time()
    for source_name, url_tpl in SOURCES:
        url = url_tpl.format(path=item["repo_path"])
        for attempt in range(1, MAX_ATTEMPTS_PER_SOURCE + 1):
            try:
                free = shutil.disk_usage(target_dir).free
                need = expected - have
                if free < need + DISK_MARGIN:
                    raise SystemExit(
                        f"[fail] 磁盘空间不足：还需 {human(need)}，余量 {human(free)}")
                resp = open_resolved(url, have if have else None)
                code = resp.status
                total = remote_total(resp, expected)
                if total != expected:
                    raise RuntimeError(
                        f"远端体积 {total} 与清单 {expected} 不一致，清单可能过期，已中止")
                mode = "ab"
                if code == 200 and have:
                    print(f"[info] {source_name} 不支持续传，重新下载")
                    have = 0
                elif code == 206:
                    pass
                elif code not in (200, 206):
                    raise RuntimeError(f"HTTP {code}")

                last_draw = 0.0
                with part.open(mode) as out:
                    while True:
                        block = resp.read(CHUNK)
                        if not block:
                            break
                        out.write(block)
                        have += len(block)
                        now = time.time()
                        if now - last_draw >= 0.5 or have == expected:
                            # 均速按整个下载会话累计计算，断点重试后依然准确
                            overall = have / (now - session_started) if now > session_started else 0
                            remain = (expected - have) / overall if overall > 0 else 0
                            pct = have * 100 // expected
                            print_line(
                                f"[{item['key']}:{source_name}] {pct:3d}%  "
                                f"{human(have)}/{human(expected)}  "
                                f"{human(int(overall))}/s  ETA {eta(remain)}")
                            last_draw = now
                resp.close()

                if have != expected:
                    raise RuntimeError(f"连接提前结束，已完成 {human(have)}/{human(expected)}")
                os.replace(part, target)
                print(f"\n[done] {target} ({human(expected)})")
                if checksum:
                    digest = sha256_file(target, expected)
                    if digest != item["sha256"]:
                        raise SystemExit(
                            f"[fail] {target.name} SHA256 不符，请重跑本命令（会自动续传）。\n"
                            f"  实际 {digest}\n  期望 {item['sha256']}")
                    print(f"[checksum] {target.name} SHA256 通过")
                return "downloaded"
            except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout,
                    TimeoutError, ConnectionError, OSError, RuntimeError) as exc:
                try:
                    resp.close()  # type: ignore[possibly-undefined]
                except Exception:
                    pass
                have = part.stat().st_size if part.exists() else 0
                last_err = f"{source_name} 第{attempt}次尝试失败: {exc}"
                if attempt < MAX_ATTEMPTS_PER_SOURCE:
                    wait = RETRY_BACKOFF[attempt - 1]
                    print(f"\n[retry] {last_err}；{wait}s 后从 {human(have)} 断点续传")
                    time.sleep(wait)
                else:
                    print(f"\n[warn] {source_name} 多次失败，切换备用源（断点保留）")
    raise SystemExit(f"[fail] {item['name']} 下载失败：{last_err}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Z-Image-Turbo ComfyUI 三件套下载器（断点续传 / 双源回退 / 校验）")
    parser.add_argument("--models-root",
                        default=os.environ.get("COMFYUI_MODELS", DEFAULT_MODELS_ROOT),
                        help=f"ComfyUI models 根目录，默认 {DEFAULT_MODELS_ROOT}")
    parser.add_argument("--only", choices=[f["key"] for f in FILES],
                        help="只下载指定组件：unet / clip / vae")
    parser.add_argument("--checksum", action="store_true",
                        help="落盘后校验 ModelScope 官方 SHA256（约多花几分钟读盘）")
    parser.add_argument("--force", action="store_true",
                        help="目标文件已存在也强制重新下载")
    parser.add_argument("--dry-run", action="store_true",
                        help="只打印下载计划与磁盘空间，不发起任何下载")
    args = parser.parse_args()

    models_root = Path(args.models_root)
    items = [f for f in FILES if (not args.only or f["key"] == args.only)]
    total = sum(f["size"] for f in items)

    print("== Z-Image-Turbo 下载计划 ==")
    print(f"模型根目录 : {models_root}")
    for f in items:
        print(f"  {f['key']:4s} {human(f['size']):>10s}  ->  "
              f"{f['subdir']}/{f['name']}")
    print(f"合计       : {human(total)}（{total} 字节）")

    if args.dry_run:
        if models_root.exists():
            free = shutil.disk_usage(models_root).free
            print(f"磁盘余量   : {human(free)}（红线 {human(DISK_MARGIN)} + 待下载量）")
        else:
            print(f"磁盘余量   : 目录尚不存在，下载时会自动创建")
        print("dry-run 结束，未下载任何文件。")
        return 0

    results = []
    for item in items:
        results.append((item["name"], download_one(item, models_root, args.checksum, args.force)))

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
        print("\n[中断] 已保留 .part 分片，重跑同一命令即可续传。")
        raise SystemExit(130)
