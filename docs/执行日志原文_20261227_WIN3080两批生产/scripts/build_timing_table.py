# -*- coding: utf-8 -*-
import argparse, datetime, json, pathlib, subprocess, sys

parser = argparse.ArgumentParser()
parser.add_argument("--episodes-root", required=True)
parser.add_argument("--prefixes", nargs="+", required=True)
parser.add_argument("--hist", default=r"E:\video\_qa_temp\comfy_history_20261227.json")
parser.add_argument("--out", required=True)
args = parser.parse_args()

stats_json = str(pathlib.Path(args.out).with_suffix(".stats.json"))
subprocess.run([
    sys.executable, r"E:\video\_qa_temp\collect_production_stats.py",
    "--episodes-root", args.episodes_root,
    "--prefixes", *args.prefixes,
    "--out", stats_json,
], check=True)

hist = json.loads(pathlib.Path(args.hist).read_text(encoding="utf-8"))
pmap = {}
for pid, item in hist.items():
    msgs = (item.get("status") or {}).get("messages", [])
    t0 = next((m[1].get("timestamp") for m in msgs if m[0] == "execution_start"), None)
    t1 = next((m[1].get("timestamp") for m in msgs if m[0] in ("execution_success", "execution_error")), None)
    pmap[pid] = (t0, t1)


def fmt_ts(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else None


def fmt_ms(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M:%S") if ms else None


stats = json.loads(pathlib.Path(stats_json).read_text(encoding="utf-8"))
out = {}
for ep in stats:
    eid = ep["episode_id"]
    ep_dir = pathlib.Path(ep["dir"])
    ff = {}
    croot = ep_dir / "02_剧情卡/候选"
    if croot.is_dir():
        for shdir in sorted(croot.iterdir()):
            if not shdir.is_dir():
                continue
            imgs = []
            for kd in shdir.iterdir():
                if kd.is_dir():
                    for nm in ("01.jpg", "02.jpg"):
                        if (kd / nm).is_file():
                            imgs.append(kd / nm)
            if imgs:
                mts = sorted(p.stat().st_mtime for p in imgs)
                groups = []
                for m in mts:
                    if not groups or m - groups[-1][-1] > 60:
                        groups.append([])
                    groups[-1].append(m)
                ff[shdir.name] = [{"first": fmt_ts(g[0]), "last": fmt_ts(g[-1]), "span_sec": round(g[-1] - g[0], 1), "n_imgs": len(g)} for g in groups]
    # 剪辑渲染墙钟：final.mp4 与 render.json mtime 差近似 + final_verify mtime
    rdir = ep_dir / "06_剪映工程/render"
    render_wall = None
    if (rdir / "final.mp4").is_file() and (rdir / "render.json").is_file():
        # render.json 在渲染结束写入，final_verify.json 在验收结束写入
        t_end_render = (rdir / "render.json").stat().st_mtime
        # 找干净视频 clean.mp4 开始时间（无则取目录内最早产物）
        mp4s = list(rdir.glob("*.mp4"))
        if mp4s:
            t_first = min(p.stat().st_mtime for p in mp4s if p.stat().st_size > 0)
            render_wall = round(t_end_render - t_first, 2)

    ep_row = {
        "title": ep["title"], "primary_selling_point": ep["primary_selling_point"],
        "secondary_selling_points": ep["secondary_selling_points"], "tail_subtitle": ep["tail_subtitle"],
        "target_duration": ep["target_duration"], "delivery_duration": ep["delivery_duration"],
        "delivery_time": ep["delivery_time"], "delivery_verdict": ep["delivery_verdict"],
        "delivery_sha256": ep["delivery_sha256"], "fv_verdict": ep["final_verify_verdict"],
        "fv_warns": ep["final_verify_warns"], "render_wall_est_sec": render_wall,
        "firstframe_groups": ff, "shots": [],
    }
    for sh in ep["shots"]:
        atts = []
        for a in sh["attempts"]:
            pid = a.get("prompt_id")
            t0, t1 = pmap.get(pid, (None, None))
            atts.append({
                "run_id": a.get("run_id"), "seed": a.get("seed"), "prompt_id": pid,
                "start": fmt_ms(t0), "end": fmt_ms(t1),
                "wall_sec": round((t1 - t0) / 1000, 2) if (t0 and t1) else None,
                "gen_sec": a.get("generation_sec"), "verdict": a.get("verdict"), "reasons": a.get("reasons"),
                "manual_ledger_only": a.get("manual_ledger_only", False),
            })
        ep_row["shots"].append({
            "id": sh["id"], "attempts": atts, "n_attempts_3080": sh["attempts_count"],
            "h3_gen_sum_sec": sh["h3_generation_sec_sum"],
            "clip_mtime": sh["clip_mtime"], "src_asr_verdict": sh["src_asr_verdict"],
            "src_asr_sec_est": sh["src_asr_plus_qa_sec_est"], "src_min_sim": sh["src_min_similarity"],
            "speed_factor": sh["speed_factor"], "fast_asr_sec_est": sh["fast_asr_sec_est"],
            "fast_asr_verdict": sh["fast_asr_verdict"], "visual_verdict": sh["visual_verdict"],
        })
    out[eid] = ep_row

pathlib.Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for eid, e in out.items():
    ts0 = [a["start"] for s in e["shots"] for a in s["attempts"] if a["start"]]
    ts1 = [a["end"] for s in e["shots"] for a in s["attempts"] if a["end"]]
    first_pass = sum(1 for s in e["shots"] if s["attempts"] and s["attempts"][0]["verdict"] == "pass")
    print(f"{eid}: H3 {min(ts0) if ts0 else '-'} ~ {max(ts1) if ts1 else '-'} 交付 {e['delivery_time']} 时长 {e['delivery_duration']} 首过 {first_pass}/{len(e['shots'])}")
print("WROTE", args.out)
