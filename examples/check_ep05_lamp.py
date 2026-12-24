"""只读检查 ep_05 第二镜固定机位的云形壁灯。输入 10.125 秒原速片或本轮 3×4 抽帧拼图。"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from ffmpeg_path import require_ffmpeg

COUNT = 11
SIZE = 80 * 44
THRESHOLD = 40  # 8 位灰度平均绝对差，仅按本场景 12-24 的拼图选取


def check(source: Path) -> dict:
    source = source.resolve()
    if not source.is_file() or source.suffix.lower() not in (".mp4", ".jpg", ".png"):
        raise ValueError("请指定 shot_02.mp4 或本轮 shot_02_sheet.jpg / .png")
    sheet = source.suffix.lower() != ".mp4"
    # 拼图忽略最后一格黑底。原片保留首帧及每个整秒的第一帧，避免 fps=1 取到半秒附近。
    sample = "untile=3x4" if sheet else "setpts=PTS-STARTPTS,select='gte(t,selected_n)'"
    pixels = subprocess.check_output([
        require_ffmpeg(), "-nostdin", "-v", "error", "-i", str(source), "-map", "0:v:0",
        "-vf", sample + ",scale=270:476,format=gray,crop=80:44:46:128",
        "-fps_mode", "passthrough", "-frames:v", str(COUNT), "-f", "rawvideo", "pipe:1",
    ], timeout=60)
    if len(pixels) != COUNT * SIZE:
        raise ValueError("未取到完整的 11 个样本，请核对是否为本轮原速片")
    base = pixels[:SIZE]
    total = sum(base)
    if not total:
        raise ValueError("基准区域全黑，请人工核对首帧和机位")

    samples, review = [], []
    for i in range(COUNT):
        frame = pixels[i * SIZE : (i + 1) * SIZE]
        difference = sum(abs(v - ref) for v, ref in zip(frame, base)) / SIZE
        samples.append({"index": i, "relative_brightness": round(sum(frame) / total, 3),
                        "mean_abs_diff": round(difference, 1)})
        if difference >= THRESHOLD:
            review.append(i)
    return {
        "source": str(source), "unit": "tile_index" if sheet else "second",
        "threshold": THRESHOLD, "review": review, "samples": samples,
        "note": ("拼图格号从 0 起，每格约 0.92 秒，时间以原片为准。" if sheet else "")
                + "仅提示壁灯区域变化，运镜和光照也会触发。须人工看完整镜头并试听。",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    try:
        print(json.dumps(check(parser.parse_args().source), ensure_ascii=False, indent=2))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
