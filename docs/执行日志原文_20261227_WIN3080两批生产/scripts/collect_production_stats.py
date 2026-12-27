# -*- coding: utf-8 -*-
"""汇总战役下指定集的真实生产与验收数据，输出 JSON 供最终报告引用。"""
import argparse, json, pathlib, time


def ts(p: pathlib.Path):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p.stat().st_mtime)) if p.is_file() else None


def ep_stats(ep_dir: pathlib.Path):
    ej = json.loads((ep_dir / "episode.json").read_text(encoding="utf-8"))
    st = json.loads((ep_dir / "state.json").read_text(encoding="utf-8")) if (ep_dir / "state.json").is_file() else {}
    sh_state = st.get("shots") or {}

    # 收集本集所有 run.json（含 WIN-4090D 历史与本机重跑）
    runs = []
    rdir = ep_dir / "05_ComfyUI工作流/runs"
    if rdir.is_dir():
        for rp in sorted(rdir.glob("*/run.json")):
            try:
                d = json.loads(rp.read_text(encoding="utf-8"))
                d["_path"] = str(rp)
                runs.append(d)
            except Exception:
                pass

    shots_out = []
    for sh in ej["shots"]:
        sid = sh["id"]
        n = int(sid.split("_")[1])
        sst = sh_state.get(sid) or {}
        h3 = sst.get("h3") or {}
        spd = sst.get("speed") or {}
        attempts = []
        for run in runs:
            for a in run.get("shots") or []:
                if a.get("id") == sid and a.get("generation_sec") is not None:
                    attempts.append({
                        "run_id": run.get("run_id"), "machine": run.get("machine"),
                        "run_started_at": run.get("started_at"), "run_finished_at": run.get("finished_at"),
                        "attempt": a.get("attempt"), "seed": a.get("seed"),
                        "generation_sec": a.get("generation_sec"), "verdict": a.get("verdict"),
                        "reasons": a.get("reasons"), "prompt_id": a.get("prompt_id"),
                    })
        ledger_attempts = h3.get("attempts") or []
        # 若某条账本 fail 未出现在 run.json（如手工补记账），合并进来避免漏记
        known_pairs = {(a["run_id"], a["seed"]) for a in attempts}
        for la in ledger_attempts:
            if (la.get("run"), la.get("seed")) not in known_pairs:
                attempts.append({
                    "run_id": la.get("run"), "machine": "WIN-3080(ledger)",
                    "seed": la.get("seed"), "generation_sec": None,
                    "verdict": la.get("verdict"), "reasons": la.get("reasons"),
                    "ledger_at": la.get("at"), "manual_ledger_only": True,
                })
        attempts.sort(key=lambda x: x.get("run_id") or "")
        clip = ep_dir / f"04_切片视频/{sid}.mp4"
        asr_p = ep_dir / f"03_分镜/qa/{sid}.asr.json"
        fast_mp4 = ep_dir / f"04_切片视频/fast/fast_{n:02d}.mp4"
        fast_asr_p = ep_dir / f"03_分镜/qa/fast_{n:02d}.asr.json"
        asr = json.loads(asr_p.read_text(encoding="utf-8")) if asr_p.is_file() else {}
        fasr = json.loads(fast_asr_p.read_text(encoding="utf-8")) if fast_asr_p.is_file() else {}
        vis_p = ep_dir / f"03_分镜/qa/{sid}.visual.json"
        vis = json.loads(vis_p.read_text(encoding="utf-8")) if vis_p.is_file() else None

        # 原速听写+QA 耗时：clip mtime -> asr mtime
        src_asr_sec = round(asr_p.stat().st_mtime - clip.stat().st_mtime, 2) if clip.is_file() and asr_p.is_file() else None
        # 变速 mp4 mtime -> fast asr mtime（注：fast mp4 mtime 之后紧跟着本次变速 ASR；首个 fast mp4 则相对前镜 fast asr）
        fast_asr_sec = round(fast_asr_p.stat().st_mtime - fast_mp4.stat().st_mtime, 2) if fast_mp4.is_file() and fast_asr_p.is_file() else None

        matches = asr.get("matches") or []
        sims = [m.get("similarity") for m in matches if isinstance(m.get("similarity"), (int, float))]
        shots_out.append({
            "id": sid,
            "cast": sh.get("cast"),
            "mode": sh.get("mode") or sh.get("first_frame_mode"),
            "say": sh.get("say"),
            "h3_status": h3.get("status"),
            "selected_seed": h3.get("selected_seed"),
            "attempts_count": sum(1 for a in attempts if (a.get("machine") or "").startswith("WIN-3080")),
            "ledger_attempts_count": len(ledger_attempts),
            "attempts": [a for a in attempts if (a.get("machine") or "").startswith("WIN-3080")],
            "all_machine_attempts_count": len(attempts),
            "h3_generation_sec_sum": round(sum(a["generation_sec"] or 0 for a in attempts if (a.get("machine") or "").startswith("WIN-3080")), 2),
            "clip_mtime": ts(clip),
            "src_asr_mtime": ts(asr_p),
            "src_asr_plus_qa_sec_est": src_asr_sec,
            "src_asr_verdict": asr.get("verdict"),
            "src_asr_text": "".join(s.get("text", "") for s in asr.get("segments") or []),
            "src_min_similarity": min(sims) if sims else (1.0 if asr.get("no_dialogue") else None),
            "speed_factor": spd.get("factor"),
            "speed_status": spd.get("status"),
            "fast_mp4_mtime": ts(fast_mp4),
            "fast_asr_mtime": ts(fast_asr_p),
            "fast_asr_sec_est": fast_asr_sec,
            "fast_asr_verdict": fasr.get("verdict"),
            "visual_verdict": (vis or {}).get("verdict"),
            "visual_note": (vis or {}).get("note") or (vis or {}).get("reason"),
        })

    fv_p = ep_dir / "06_剪映工程/render/final_verify.json"
    fv = json.loads(fv_p.read_text(encoding="utf-8")) if fv_p.is_file() else {}
    dlv_p = ep_dir / "07_交付/delivery.json"
    dlv = json.loads(dlv_p.read_text(encoding="utf-8")) if dlv_p.is_file() else {}

    return {
        "episode_id": ej.get("episode_id"),
        "title": ej.get("title"),
        "dir": str(ep_dir),
        "primary_selling_point": ej.get("primary_selling_point"),
        "secondary_selling_points": ej.get("secondary_selling_points"),
        "tail_subtitle": ej.get("tail_subtitle"),
        "target_duration": ej.get("planned_duration"),
        "h3_attempt_limit": None,
        "shots": shots_out,
        "total_h3_generation_sec": round(sum(s["h3_generation_sec_sum"] for s in shots_out), 2),
        "total_h3_attempts": sum(s["attempts_count"] for s in shots_out),
        "first_pass_shots": sum(1 for s in shots_out if s["attempts_count"] == 1 and s["h3_status"] == "passed"),
        "n_shots": len(shots_out),
        "final_verify_verdict": fv.get("verdict"),
        "final_verify_duration": (fv.get("info") or {}).get("duration"),
        "final_verify_warns": [r for r in fv.get("results", []) if r.get("verdict") != "OK"],
        "delivery_verdict": dlv.get("verdict"),
        "delivery_time": dlv.get("time"),
        "delivery_sha256": dlv.get("sha256"),
        "delivery_duration": (dlv.get("duration") or {}).get("actual_sec"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes-root", type=pathlib.Path, required=True)
    ap.add_argument("--prefixes", nargs="+", required=True)
    ap.add_argument("--out", type=pathlib.Path, required=True)
    a = ap.parse_args()
    out = []
    for d in sorted(a.episodes_root.iterdir()):
        if d.is_dir() and any(d.name.startswith(p) for p in a.prefixes):
            out.append(ep_stats(d))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for e in out:
        print(f"{e['episode_id']} shots={e['n_shots']} h3_attempts={e['total_h3_attempts']} first_pass={e['first_pass_shots']}/{e['n_shots']} h3_gen_sum={e['total_h3_generation_sec']}s fv={e['final_verify_verdict']} dlv={e['delivery_verdict']} dur={e['delivery_duration'] or e['final_verify_duration']}")


if __name__ == "__main__":
    main()
