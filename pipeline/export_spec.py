"""Export checks shared by the local renderer and optional Jianying rounds."""

SUB_CENTER = 0.76


def expectation(plan: dict, subtitles: list[dict], tail_subtitle: bool, bgm: bool) -> dict:
    tc = plan.get("tail_card")
    return {
        "width": 720, "height": 1280, "fps": 24,
        "duration": plan["total"],
        "transitions": [t["time"] for t in plan["transitions"]],
        "subtitle_center": plan.get("style", {}).get("subtitle_center", SUB_CENTER),
        "tail_center": plan.get("style", {}).get("tail_center", .80),
        "tail": {"start": tc["start"], "end": tc["end"]} if tc else None,
        "subtitles": [{"start": s["start"], "end": s["end"], "text": "／".join(s["lines"])} for s in subtitles],
        "tail_subtitle": ({"start": tc["start"], "end": tc["end"], "text": "／".join(tc["subtitle"])}
                          if tail_subtitle and tc and tc.get("subtitle") else None),
        "bgm": bgm,
    }
