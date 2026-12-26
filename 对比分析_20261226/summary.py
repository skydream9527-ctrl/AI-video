import json

d = json.load(open(r"E:\video\对比分析_20261226\all.json", encoding="utf-8"))
print(f"{'tag':<12}{'segs':>5}{'sp_t':>7}{'c/s_sp':>8}{'silN':>6}{'silT':>7}{'f3s':>7}{'spRMS':>7}{'nonRMS':>8}{'cuts':>6}{'avgShot':>8}{'motF3':>7}")
for r in d:
    sp = r["speech"]
    sil = r["silences_-40dB_0.35s"]
    sil_t = sum((e - s) for s, e in sil if e)
    al = r.get("audio_levels", {})
    fd = r["framediff"]
    dur = r["probe"]["duration"]
    ncut = len(fd["cuts"])
    print(f"{r['tag']:<12}{sp['n_segments']:>5}{sp['speech_time']:>7.1f}{sp['chars_per_sec_speech'] or 0:>8.2f}"
          f"{len(sil):>6}{sil_t:>7.1f}{al.get('first3s_rms_db', 0):>7.1f}{al.get('speech_rms_db', 0):>7.1f}"
          f"{al.get('nonspeech_rms_db', 0):>8.1f}{ncut:>6}{dur / (ncut + 1):>8.2f}{fd.get('motion_first3s') or 0:>7.2f}")
