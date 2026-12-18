# -*- coding: utf-8 -*-
"""字幕客观检测：对比两版视频在字幕时间点底部区域的像素差异。
字幕=白字黑描边，位于底部约78%高度。若字幕真实渲染，
final 相对 cal 在同一时刻底部条带应有大量高亮像素差。
用法: python subtitle_check.py <videoA> <videoB> <t1,t2,...> <outdir>
输出每个时间点: 底部条带(y 70%-92%)差异像素统计 + 全帧差异统计 + 差异图。
"""
import subprocess, sys, os
import numpy as np

FFMPEG = r"C:\Users\Zz\.workbuddy\mcp-servers\comfy-mcp\venv\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe"

def grab(video, t, out):
    subprocess.run([FFMPEG, "-y", "-ss", str(t), "-i", video,
                    "-frames:v", "1", "-q:v", "2", out],
                   capture_output=True, check=True)

def load(path):
    # 用 ffmpeg 转 raw rgb24 再读，避免依赖 PIL
    raw = path + ".rgb"
    subprocess.run([FFMPEG, "-y", "-i", path, "-f", "rawvideo",
                    "-pix_fmt", "rgb24", raw], capture_output=True, check=True)
    # 720x1280
    data = np.fromfile(raw, dtype=np.uint8)
    os.remove(raw)
    h, w = 1280, 720
    return data.reshape(h, w, 3).astype(np.int16)

def main():
    va, vb, ts, outdir = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    os.makedirs(outdir, exist_ok=True)
    for t in ts.split(","):
        t = float(t)
        pa, pb = os.path.join(outdir, f"a_{t:06.2f}.jpg"), os.path.join(outdir, f"b_{t:06.2f}.jpg")
        grab(va, t, pa); grab(vb, t, pb)
        A, B = load(pa), load(pb)
        diff = np.abs(A - B).max(axis=2)
        band = diff[896:1178, :]   # y 70%-92%
        full_changed = int((diff > 30).sum())
        band_changed = int((band > 30).sum())
        # 白字检测: B 相对 A 新增的高亮像素(>200)且 A 对应处不亮
        bright_new = int(((B.max(axis=2) > 200) & (A.max(axis=2) < 150))[896:1178, :].sum())
        print(f"t={t:6.2f}s  full_diff_px={full_changed:8d}  band_diff_px={band_changed:8d}  new_white_px={bright_new:6d}")
        # 差异可视化
        vis = np.zeros_like(A, dtype=np.uint8)
        vis[..., 0] = np.clip(diff * 3, 0, 255).astype(np.uint8)
        vp = os.path.join(outdir, f"diff_{t:06.2f}.rgb")
        vis.tofile(vp)
        subprocess.run([FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", "720x1280", "-i", vp,
                        os.path.join(outdir, f"diff_{t:06.2f}.jpg")],
                       capture_output=True, check=True)
        os.remove(vp)

if __name__ == "__main__":
    main()
