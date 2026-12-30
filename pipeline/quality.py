"""Read-only FFmpeg measurements. Low signal is not the same as no dialogue."""
import math
import re
import subprocess


def analyze(ff, path, loudness=False):
    filters = "silencedetect=noise=-40dB:d=0.35"
    if loudness:
        filters += ",ebur128=peak=true:framelog=verbose"
    result = subprocess.run([ff, "-nostdin", "-hide_banner", "-nostats", "-i", str(path),
                             "-vn", "-af", filters, "-f", "null", "-"],
                            capture_output=True, check=True, encoding="utf8", errors="replace", timeout=600)
    intervals, start = [], None
    for event, value in re.findall(r"silence_(start|end):\s*([-\d.e+]+)", result.stderr):
        if event == "start":
            start = max(0., float(value))
        elif start is not None:
            intervals.append([start, float(value)])
            start = None
    info = {"quiet_sec": round(sum(b-a for a, b in intervals), 3), "quiet": intervals}
    if loudness:
        summary = result.stderr.rsplit("Summary:", 1)[-1]
        for field, label in (("lufs", "I"), ("lra", "LRA"), ("dbtp", "Peak")):
            match = re.search(rf"\b{label}:\s*([-\d.]+)", summary)
            if not match or not math.isfinite(float(match[1])):
                raise ValueError(f"无法测量 {field}")
            info[field] = float(match[1])
    return info


def scan(ff, path, duration):
    from verify_export import source_text_band, frame_stats

    w, h = 360, 640
    samples = subprocess.run([ff, "-nostdin", "-v", "error", "-i", str(path), "-an",
                              "-vf", f"fps=2,scale={w}:{h}", "-frames:v", "32",
                              "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                             capture_output=True, check=True, timeout=120).stdout
    step = w * h * 3
    times = [i / 2 for i in range(len(samples)//step)
             if source_text_band(samples[i*step:(i+1)*step], w, h)]
    rows = frame_stats(ff, path, 0, duration)
    diffs = [r["YDIF"] for r in rows[1:] if "YDIF" in r]
    return {**analyze(ff, path), "text_suspect_sec": times,
            "ydif_mean": round(sum(diffs) / len(diffs), 3) if diffs else None}
