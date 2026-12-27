import json
import statistics as st
d = json.load(open(r"E:\video\pipeline\_work\perf_20261226\quality\quality_all.json", encoding="utf-8"))
hdr = ["tag", "dur", "chars", "c/s", "cov", "1st", "maxgap", "sil", "cuts",
       "mot3s", "LUFS", "peak", "sp_rms", "nonsp_rms", "1st3_rms"]
print(" | ".join(hdr))
for r in d:
    p, l, s, f, a = r["probe"], r["loudness"], r["speech"], r["framediff"], r["audio_levels"]
    sil = sum((b - a) for a, b in r["silences_-40dB_0.35s"] if b is not None)
    vals = [r["tag"], p["duration"], s["chars"], s["chars_per_sec_total"],
            s["speech_coverage"], s["first_speech_start"], s["max_gap"], sil,
            len(f["cuts"]), f["motion_first3s"], l["integrated_lufs"],
            l["true_peak_dbfs"], a["speech_rms_db"], a["nonspeech_rms_db"], a["first3s_rms_db"]]
    print(" | ".join(str(round(v, 2) if isinstance(v, float) else v) for v in vals))
b1 = [r for r in d if r["tag"] in ("ep_02", "ep_03", "ep_04", "ep_06")]
b2 = [r for r in d if r["tag"] in ("ep_07", "ep_08", "ep_09", "ep_10")]
for name, g in (("batch1", b1), ("batch2", b2)):
    print(name,
          "mean c/s", round(st.mean(r["speech"]["chars_per_sec_total"] for r in g), 2),
          "mean chars", round(st.mean(r["speech"]["chars"] for r in g), 1),
          "mean cov", round(st.mean(r["speech"]["speech_coverage"] for r in g), 2),
          "mean 1st", round(st.mean(r["speech"]["first_speech_start"] for r in g), 2),
          "mean maxgap", round(st.mean(r["speech"]["max_gap"] or 0 for r in g), 2),
          "mean sil", round(st.mean(sum((b - a) for a, b in r["silences_-40dB_0.35s"]
                                        if b is not None) for r in g), 2),
          "mean mot3s", round(st.mean(r["framediff"]["motion_first3s"] for r in g), 2))
