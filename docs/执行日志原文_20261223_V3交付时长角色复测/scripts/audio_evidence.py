# -*- coding: utf-8 -*-
"""角色/原声证据：voice.wav 规格、客观响度与 ASR 转写（不能替代人耳听感）。"""
import json
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
REVIEW = ROOT / "pipeline" / "_work" / "cast_reviews" / "review_wx44tpm1"
OUT = ACC / "reports" / "音频证据"
FF = Path(r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe")
FFPROBE = FF.parent / "ffprobe.exe"


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    for role in ("role_01", "role_02"):
        wav = REVIEW / role / "voice.wav"
        with wave.open(str(wav), "rb") as w:
            info = {"channels": w.getnchannels(), "sample_rate": w.getframerate(),
                    "sample_width": w.getsampwidth(), "frames": w.getnframes(),
                    "duration_sec": round(w.getnframes() / w.getframerate(), 3),
                    "bytes": wav.stat().st_size}
        loud = run([str(FF), "-hide_banner", "-nostats", "-i", str(wav),
                    "-af", "volumedetect", "-f", "null", "-"])
        peak = [l.strip() for l in loud.stderr.splitlines() if "max_volume" in l or "mean_volume" in l]
        silence = run([str(FF), "-hide_banner", "-nostats", "-i", str(wav),
                       "-af", "silencedetect=noise=-35dB:d=0.3", "-f", "null", "-"])
        sil = [l.strip() for l in silence.stderr.splitlines() if "silence_" in l]
        entry = {"wav": str(wav), "exists": wav.is_file(),
                 "sha256": __import__("hashlib").sha256(wav.read_bytes()).hexdigest() if wav.is_file() else "",
                 "probe": info, "loudness": peak, "silence_events": sil[:20]}
        try:
            from faster_whisper import WhisperModel
            model = WhisperModel("small", device="cpu")
            segs, _ = model.transcribe(str(wav), language="zh", vad_filter=False)
            entry["asr"] = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text} for s in segs]
        except Exception as e:
            entry["asr"] = ["ASR 不可用: %s" % e]
        report[role] = entry
        print("== %s ==" % role)
        print("  probe: %s" % entry["probe"])
        print("  loudness: %s" % peak)
        print("  silence events: %d" % len(sil))
        print("  asr: %s" % entry["asr"])
    (OUT / "audio_evidence.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出: %s" % (OUT / "audio_evidence.json"))


if __name__ == "__main__":
    main()
