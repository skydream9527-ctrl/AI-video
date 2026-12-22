"""Report only logged GPU submissions. Never infer generation time from clip length."""

import json
from collections import defaultdict

from campaign import _resolve_episode_dir, delivery_status
from orchestrator import SHOTS, batches, read


def ratio(value, total):
    return round(value / total, 4) if total else None


def summarize(folder):
    episodes = read(folder / "campaign_plan.json")["episodes"]
    cfg = read(folder / "brief.json") if (folder / "brief.json").exists() else {}
    seen = set()
    rows = []
    for group, items in enumerate(batches(episodes, cfg.get("batch_size", 4))):
        for item in items:
            root = _resolve_episode_dir(folder, item)
            path = root / SHOTS
            data = read(path) if path.is_file() else {}
            shots = defaultdict(list)
            elapsed = 0
            records = [read(p) for p in path.parent.glob("runs/*/run.json")]
            for record in sorted(
                records, key=lambda r: (r.get("started_at", ""), r.get("run_id", ""))
            ):
                elapsed += record.get("elapsed_sec") or 0
                for attempt in record.get("shots", []):
                    pid = attempt.get("prompt_id")
                    if not pid or pid in seen or attempt.get("skipped"):
                        continue
                    seen.add(pid)
                    shots[attempt["id"]].append(attempt)
            jobs = [a for attempts in shots.values() for a in attempts]
            timed = [
                a["generation_sec"] for a in jobs if a.get("generation_sec") is not None
            ]
            spec = data.get("spec", {})
            params = {
                k: spec[k]
                for k in ("width", "height", "fps", "seconds", "steps", "cfg")
                if k in spec
            }
            params["speed"] = data.get("speedup", {}).get("factor")
            rows.append(
                {
                    "episode": item["id"],
                    "batch": group,
                    "template": item.get("template", ""),
                    "params": params,
                    "shots": len(shots),
                    "attempts": len(jobs),
                    "retries": len(jobs) - len(shots),
                    "first_pass": sum(
                        a[0].get("verdict") == "pass" for a in shots.values()
                    ),
                    "passes": sum(a.get("verdict") == "pass" for a in jobs),
                    "max_attempts": max(map(len, shots.values()), default=0),
                    "run_sec": round(elapsed, 2),
                    "generation_sec": round(sum(timed), 3) if timed else None,
                    "timed_attempts": len(timed),
                    "verified": int(
                        (root / "06_剪映工程/rounds/r04_verify.json").is_file()
                        and read(root / "06_剪映工程/rounds/r04_verify.json").get(
                            "verdict"
                        )
                        == "PASS"
                    ),
                    "delivered": int(delivery_status(root) == "delivered"),
                }
            )

    def rollup(group):
        total = {
            k: round(sum(r[k] for r in group), 3)
            for k in (
                "shots",
                "attempts",
                "retries",
                "first_pass",
                "passes",
                "run_sec",
                "timed_attempts",
                "verified",
                "delivered",
            )
        }
        return {
            **total,
            "episodes": len(group),
            "first_pass_rate": ratio(total["first_pass"], total["shots"]),
            "delivery_rate": ratio(total["delivered"], len(group)),
            "verify_rate": ratio(total["verified"], len(group)),
            "mean_generation_sec": ratio(
                sum(r["generation_sec"] or 0 for r in group), total["timed_attempts"]
            ),
        }

    def by(field):
        groups = defaultdict(list)
        for row in rows:
            key = row[field]
            groups[
                json.dumps(key, sort_keys=True) if isinstance(key, dict) else str(key)
            ].append(row)
        return {k: rollup(g) for k, g in groups.items()}

    return {
        "total": rollup(rows),
        "by_batch": by("batch"),
        "by_template": by("template"),
        "by_parameters": by("params"),
        "episodes": rows,
    }
