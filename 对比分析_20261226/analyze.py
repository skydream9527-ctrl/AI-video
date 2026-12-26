import json, os, re, subprocess, sys, wave, math
import numpy as np

FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
OUT = r"E:\video\对比分析_20261226"
os.makedirs(OUT, exist_ok=True)
TMP = os.path.join(OUT, "_tmp")
os.makedirs(TMP, exist_ok=True)

def run(cmd, binary=False):
    p = subprocess.run(cmd, capture_output=True)
    if binary:
        return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

def probe(path):
    rc, so, se = run([FF, "-hide_banner", "-i", path])
    dur = None
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", se)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    br = re.search(r"bitrate:\s*(\d+) kb/s", se)
    v = re.search(r"Stream #\d+:\d+.*?Video:\s*(\w+).*?,\s*(\d+)x(\d+).*?,\s*([\d.]+) fps", se)
    a = re.search(r"Stream #\d+:\d+.*?Audio:\s*(\w+).*?,\s*(\d+) Hz,\s*(\w+)", se)
    return {
        "duration": dur,
        "bitrate_kbps": int(br.group(1)) if br else None,
        "vcodec": v.group(1) if v else None,
        "width": int(v.group(2)) if v else None,
        "height": int(v.group(3)) if v else None,
        "fps": float(v.group(4)) if v else None,
        "acodec": a.group(1) if a else None,
        "sample_rate": int(a.group(2)) if a else None,
        "channels": a.group(3) if a else None,
    }

def loudness(path):
    rc, so, se = run([FF, "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
                      "-af", "ebur128=peak=true", "-f", "null", "-"])
    def last(pat):
        ms = re.findall(pat, se)
        return float(ms[-1]) if ms else None
    return {
        "integrated_lufs": last(r"I:\s*(-?[\d.]+) LUFS"),
        "lra_lu": last(r"LRA:\s*(-?[\d.]+) LU"),
        "true_peak_dbfs": last(r"Peak:\s*(-?[\d.]+) dBFS"),
    }

def silences(path, noise="-40dB", d=0.35):
    rc, so, se = run([FF, "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
                      "-af", f"silencedetect=noise={noise}:d={d}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", se)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", se)]
    out = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else None
        out.append([round(s, 2), round(e, 2) if e is not None else None])
    return out

def framediff(path, fps=12, size=64):
    rc, raw, se = run([FF, "-v", "error", "-i", path, "-vf", f"fps={fps},scale={size}:{size},format=gray",
                       "-f", "rawvideo", "-"], binary=True)
    arr = np.frombuffer(raw, dtype=np.uint8)
    n = arr.size // (size * size)
    if n < 2:
        return {"frames": n, "cuts": [], "motion_mean": None, "motion_p95": None}
    fr = arr[: n * size * size].reshape(n, size, size).astype(np.float32)
    d = np.abs(fr[1:] - fr[:-1]).mean(axis=(1, 2))
    med = float(np.median(d))
    thr = max(10.0, 4.0 * med)
    cuts = []
    for i, v in enumerate(d):
        if v > thr:
            lo = max(0, i - 6)
            hi = min(len(d), i + 7)
            local = np.median(np.delete(d[lo:hi], i - lo))
            if v > 3.0 * local:
                cuts.append(round((i + 1) / fps, 2))
    per_sec = [float(d[i:i + fps].mean()) for i in range(0, len(d), fps)]
    return {
        "frames": int(n),
        "cuts": cuts,
        "motion_mean": round(float(d.mean()), 2),
        "motion_median": round(med, 2),
        "motion_p95": round(float(np.percentile(d, 95)), 2),
        "motion_first3s": round(float(d[: fps * 3].mean()), 2),
        "motion_per_sec": [round(x, 2) for x in per_sec],
    }

def audio_rms(path):
    wav = os.path.join(TMP, "a.wav")
    run([FF, "-v", "error", "-y", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", wav])
    with wave.open(wav, "rb") as w:
        n = w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    win = 1600  # 100ms
    m = len(data) // win
    rms = np.sqrt((data[: m * win].reshape(m, win) ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    return data, db, wav

def asr(model, wav):
    segs, info = model.transcribe(wav, language="zh", word_timestamps=True, beam_size=5,
                                  initial_prompt="以下是普通话的句子。", vad_filter=False)
    out = []
    for s in segs:
        out.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                    "no_speech_prob": round(s.no_speech_prob, 3),
                    "avg_logprob": round(s.avg_logprob, 3)})
    return out

def clean(t):
    return re.sub(r"[\s,，。！？、!?.…—\-·\"'“”‘’()（）]", "", t)

def analyze(model, path, tag):
    res = {"tag": tag, "path": path}
    res["probe"] = probe(path)
    res["loudness"] = loudness(path)
    res["silences_-40dB_0.35s"] = silences(path)
    res["framediff"] = framediff(path)
    data, db, wav = audio_rms(path)
    segs = asr(model, wav)
    res["asr_segments"] = segs
    text = "".join(s["text"] for s in segs)
    chars = len(clean(text))
    dur = res["probe"]["duration"] or 0
    speech_time = sum(max(0, s["end"] - s["start"]) for s in segs)
    res["speech"] = {
        "text": text,
        "chars": chars,
        "chars_per_sec_total": round(chars / dur, 2) if dur else None,
        "chars_per_sec_speech": round(chars / speech_time, 2) if speech_time else None,
        "speech_time": round(speech_time, 2),
        "speech_coverage": round(speech_time / dur, 3) if dur else None,
        "first_speech_start": segs[0]["start"] if segs else None,
        "n_segments": len(segs),
    }
    gaps = []
    for i in range(1, len(segs)):
        gaps.append(round(segs[i]["start"] - segs[i - 1]["end"], 2))
    res["speech"]["gaps"] = gaps
    res["speech"]["max_gap"] = max(gaps) if gaps else None
    # RMS inside/outside speech
    idx = np.arange(len(db)) * 0.1
    mask = np.zeros(len(db), dtype=bool)
    for s in segs:
        mask |= (idx >= s["start"]) & (idx <= s["end"])
    if mask.any() and (~mask).any():
        res["audio_levels"] = {
            "speech_rms_db": round(float(db[mask].mean()), 1),
            "nonspeech_rms_db": round(float(db[~mask].mean()), 1),
            "overall_rms_db": round(float(db.mean()), 1),
            "first3s_rms_db": round(float(db[:30].mean()), 1),
            "p10_db": round(float(np.percentile(db, 10)), 1),
            "p90_db": round(float(np.percentile(db, 90)), 1),
        }
    # frames
    base = os.path.join(OUT, "frames")
    os.makedirs(base, exist_ok=True)
    sheet = os.path.join(base, f"{tag}_sheet.jpg")
    run([FF, "-v", "error", "-y", "-i", path, "-vf", "fps=1,scale=200:-1,tile=8x4", "-frames:v", "1", "-q:v", "3", sheet])
    hook = os.path.join(base, f"{tag}_hook.jpg")
    run([FF, "-v", "error", "-y", "-t", "3", "-i", path, "-vf", "fps=4,scale=240:-1,tile=6x2", "-frames:v", "1", "-q:v", "3", hook])
    res["frames"] = {"sheet": sheet, "hook": hook}
    return res

def main():
    from faster_whisper import WhisperModel
    MODEL = sys.argv[1] if len(sys.argv) > 1 else "small"
    model = WhisperModel(MODEL, device="cpu", compute_type="int8")
    dev = "cpu"
    print("asr device:", dev, file=sys.stderr)

    items = []
    ex = r"E:\示例视频"
    for f in sorted(os.listdir(ex)):
        if f.lower().endswith(".mp4"):
            items.append((os.path.join(ex, f), "EX_" + f.split(".")[0][-6:]))
    mine_base = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
    for d in sorted(os.listdir(mine_base)):
        p = os.path.join(mine_base, d, "06_剪映工程", "render", "final.mp4")
        if os.path.exists(p):
            items.append((p, "MY_" + d.split("_")[1]))

    results = []
    for path, tag in items:
        print("analyzing", tag, file=sys.stderr)
        r = analyze(model, path, tag)
        results.append(r)
        with open(os.path.join(OUT, f"{tag}.json"), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "all.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)

    for r in results:
        print(f"\n--- {r['tag']} ---")
        print("TEXT:", r["speech"]["text"])
        print("CUTS:", r["framediff"]["cuts"])
        print("SIL:", r["silences_-40dB_0.35s"])
        print("LEVELS:", r.get("audio_levels"))
        print("MOTION/sec:", r["framediff"]["motion_per_sec"])
    print("\n=== SUMMARY ===")
    hdr = f"{'tag':<12}{'dur':>6}{'res':>10}{'fps':>5}{'kbps':>6}{'LUFS':>7}{'LRA':>6}{'TP':>6}{'cuts':>5}{'mot':>6}{'chars':>6}{'c/s':>6}{'cov':>6}{'1st':>6}{'maxgap':>7}"
    print(hdr)
    for r in results:
        p, l, s, f = r["probe"], r["loudness"], r["speech"], r["framediff"]
        print(f"{r['tag']:<12}{p['duration'] or 0:>6.1f}{str(p['width'])+'x'+str(p['height']):>10}{p['fps'] or 0:>5.0f}"
              f"{p['bitrate_kbps'] or 0:>6}{l['integrated_lufs'] if l['integrated_lufs'] is not None else 0:>7.1f}"
              f"{l['lra_lu'] if l['lra_lu'] is not None else 0:>6.1f}{l['true_peak_dbfs'] if l['true_peak_dbfs'] is not None else 0:>6.1f}"
              f"{len(f['cuts']):>5}{f['motion_mean'] or 0:>6.2f}{s['chars']:>6}{s['chars_per_sec_total'] or 0:>6.2f}"
              f"{s['speech_coverage'] or 0:>6.2f}{s['first_speech_start'] if s['first_speech_start'] is not None else -1:>6.2f}"
              f"{s['max_gap'] if s['max_gap'] is not None else 0:>7.2f}")

if __name__ == "__main__":
    main()
