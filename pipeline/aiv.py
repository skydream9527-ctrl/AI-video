"""Agent CLI. Campaign state belongs to a store, campaign, or episode. The inspiration library is repository-wide."""

import argparse
import contextlib
import json
import subprocess
import sys
from pathlib import Path

import campaign
import creative
import gates
import orchestrator
import store_intake
import store_review


def parser():
    cli = argparse.ArgumentParser(
        description="门店宣传生产。位置参数为项目目录，--json 只在标准输出写结果。"
    )
    sub = cli.add_subparsers(dest="cmd", required=True)

    def add(name, desc):
        p = sub.add_parser(name, help=desc)
        p.add_argument("root", type=Path, help="门店、战役或单集目录，依子命令而定")
        p.add_argument("--json", action="store_true")
        return p

    p = add("store", "创建门店或导入照片")
    p.add_argument("--name")
    p.add_argument("--industry", default="")
    p.add_argument("--feature", action="append", default=[])
    p.add_argument("--reason", action="append", default=[])
    p.add_argument("--photos", nargs="+")
    add("review", "核对门店并生成分析和场景库")
    p = add("story", "按文字情节、双卡、分镜与对白、成片推进单集")
    p.add_argument("--from-story", help="从文字创意编号新建独立单集")
    p.add_argument("--store", type=Path, help="新建时绑定的门店目录")
    p.add_argument("--point", help="新建时绑定的已确认主卖点")
    p.add_argument("--auto", action="store_true", help="编译通过后生成视频并渲染至待审片")
    p = add("create", "建立战役 brief 和候选池，root 为门店")
    p.add_argument("name")
    p.add_argument("--count", type=int, required=True)
    p.add_argument("--points", nargs="+", required=True)
    p.add_argument("--batch-size", type=int, default=4)
    p.add_argument("--story-first", action="store_true", help="新企划使用 30–40 秒故事、双卡、分镜流程")
    p = add("plan", "校验与排序，默认按分数筛选，可指定正式创意")
    p.add_argument("--ideas", nargs="+")
    add("check-edit", "只读核对单集时间线、媒体和验收记录，无需共享盘")
    add("stats", "按生成记录统计重试、首过率、耗时和交付率")
    add("status", "查看进度与下一步")
    add("cast-review", "按角色生成跨镜画面与原声对照").add_argument(
        "--compare", type=Path, nargs="+", default=[])
    for cmd in ("batch", "run", "resume"):
        p = add(
            cmd,
            {
                "batch": "分批建项目，0 为试片",
                "run": "按阶段执行",
                "resume": "续跑未完成的项目",
            }[cmd],
        )
        p.add_argument("--batch", type=int)
        p.add_argument("--episodes", nargs="+")
        p.add_argument("--shots", nargs="+")
        p.add_argument(
            "--stage",
            choices=["compile", "firstframe", "video", "edit", "all"],
            default="all",
        )
        if cmd == "resume":
            p.add_argument("--failed", action="store_true")
    p = add("pick", "锁定已审查的候选图，root 为单集")
    p.add_argument("shot")
    p.add_argument("number", type=int)
    p = add("review-shot", "记录当前原片与变速片的画面复核，root 为单集")
    p.add_argument("shot")
    p.add_argument("verdict", choices=("pass", "fail"))
    p.add_argument("--note", required=True, help="看过的内容、时间点及判断依据")
    p = add("review-facts", "记录当前镜头的宣传事实复听结果，root 为单集")
    p.add_argument("shot")
    p.add_argument("verdict", choices=("pass", "fail"))
    p.add_argument("--note", required=True)
    p = add("recheck", "仅重听已有片段，默认只更新变速片，root 为单集")
    p.add_argument("--shots", nargs="+")
    p.add_argument("--track", choices=("raw", "fast", "both"), default="fast")
    from qa_shot import DEFAULT_MODEL
    p.add_argument("--asr-model", default=DEFAULT_MODEL)
    p.add_argument("--asr-device", choices=("cpu", "cuda", "auto"))
    p.add_argument("--precision", choices=("default", "int8", "float32", "float16"))
    p.add_argument("--compare", action="store_true", help="仅输出新旧听写及时间差，不更新回执")
    p.add_argument("--no-words", action="store_true")
    p.add_argument("--no-vad", action="store_true")
    p = add("trim-preview", "计算对白镜头首尾静音可裁量，只读，root 为单集")
    p.add_argument("--max-loss", type=float, default=1.5)
    p.add_argument("--protect", nargs="+", help="保留整镜动作的镜号")
    p = add("review-board", "生成本机离线审阅页，root 为战役")
    p.add_argument("--batch", type=int)
    p.add_argument("--episodes", nargs="+")
    p.add_argument("--cast", action="store_true", help="同时生成跨镜角色对照")
    p.add_argument("--scan", action="store_true", help="抽样检查画内字、运动和低电平")
    p = add("apply-reviews", "核验并逐项导入审阅页的人工决定，root 为战役")
    p.add_argument("file", type=Path)
    for cmd in ("run", "resume"):
        sub.choices[cmd].add_argument(
            "--jobs", type=int, choices=range(1, 5), default=1,
            help="跨集并发数，仅 compile/edit 可大于 1；建议先试 2",
        )
        sub.choices[cmd].add_argument("--candidates", type=int, default=1)
    p = add(
        "approve", "仅在用户确认对应版本后记录审批。store 用门店目录，其余用战役目录"
    )
    p.add_argument("gate", choices=gates.ORDER)
    p.add_argument("--note", required=True)
    for cmd, help_text in (
        ("render", "用 ffmpeg 渲染并验收正式成片"),
        ("package", "打包剪映素材与 SRT"),
        ("preview", "制作离线粗剪预览"),
        ("draft", "创建新剪映草稿"),
        ("jy", "剪映分轮精修（可选）"),
    ):
        p = add(cmd, help_text + "，root 为单集")
        if cmd == "draft":
            p.add_argument("--output", required=True, type=Path)
        if cmd == "jy":
            p.add_argument("action", choices=["status", "prepare", "submit", "confirm-switch", "poll", "export", "check"])
            p.add_argument("round", nargs="?", choices=["r01", "r02", "r03", "r04"])
    for cmd in ("verify", "deliver"):
        p = add(
            cmd, "检查导出文件" if cmd == "verify" else "记录三项已通过的审查证据并交付"
        )
        p.add_argument("--video", required=True, type=Path)
        if cmd == "deliver":
            for name in ("visual", "content", "promotion"):
                p.add_argument("--" + name, required=True)
    add("claim", "认领单集，跨机时请设置 AIVIDEO_MEDIA")
    add("release", "释放本机认领的单集")
    p = sub.add_parser("media", help="按集同步媒体，依赖 AIVIDEO_MEDIA")
    p.add_argument("action", choices=("push", "pull", "verify"))
    p.add_argument("root", type=Path)
    p.add_argument("--include-candidates", action="store_true")
    p.add_argument("--json", action="store_true")
    import library

    p = sub.add_parser("library", help="检索、预览投稿、增量入库或生成浏览页")
    library.arguments(p)
    p.add_argument("--json", action="store_true")
    return cli


def dispatch(a):
    from production_guard import episode

    if a.cmd in ("story", "render", "verify", "deliver", "draft", "preview", "package",
                 "pick", "review-shot", "review-facts", "recheck", "claim", "release", "media") or (
        a.cmd == "jy" and a.action != "status"
    ):
        with episode(a.root):
            return _dispatch(a)
    return _dispatch(a)


def _dispatch(a):
    if a.cmd == "library":
        import library

        return library.run(
            a.action,
            a.query,
            a.industry,
            a.template,
            track=a.track,
            selling_kind=a.selling_kind,
            edit_style=a.edit_style,
            solo=a.solo,
            status=a.status,
            include_archived=a.include_archived,
            allow_partial=a.allow_partial,
            limit=a.limit,
        )
    root = a.root.resolve()
    import ownership

    if a.cmd == "cast-review":
        from cast_review import build

        return build([root, *a.compare])

    if a.cmd == "check-edit":
        from editing import check_edit
        return check_edit(root)
    if a.cmd == "stats":
        from production_stats import summarize

        return summarize(root)
    if a.cmd == "jy":
        if a.action == "status":
            from jy_progress import progress

            return progress(root) or {"next": "prepare"}
        if not a.round and a.action != "prepare":
            raise ValueError("剪映操作需指定轮号，请先执行 jy 单集目录 status")
    if a.cmd == "media":
        import media

        return media.sync(root, a.action, a.include_candidates)
    if a.cmd == "claim":
        return ownership.claim(root)
    if a.cmd == "release":
        return ownership.release(root)
    if a.cmd in ("story", "render", "verify", "deliver", "draft", "preview", "package", "jy", "pick", "review-shot", "review-facts", "recheck"):
        creating_story = a.cmd == "story" and a.from_story and not (root / "episode.json").exists()
        ownership.check(root, required=not creating_story and bool(ownership.mount()))
        campaign_dir = root.parent.parent
        if (campaign_dir / "brief.json").is_file():
            plan = orchestrator.read(campaign_dir / "campaign_plan.json")
            item = next(
                (
                    r
                    for r in plan["episodes"]
                    if campaign._resolve_episode_dir(campaign_dir, r) == root
                ),
                None,
            )
            if item is None:
                raise ValueError("本集不在已选企划内")
            if a.cmd == "story":
                if a.from_story or a.auto:
                    raise ValueError("企划内请用 batch 建集、run 生成视频")
                ep = orchestrator.read(root / "episode.json")
                orchestrator.check_story(item, ep)
                if ep.get("episode_id") != item["id"] or ep.get("primary_selling_point") != item["primary_selling_point"]:
                    raise ValueError("编号或主卖点偏离企划")
            waiting = gates.waiting(campaign_dir, "plan" if item.get("pilot") else "pilot")
            if waiting:
                return {"exit_code": 6, "waiting": waiting}
    if a.cmd == "story":
        import story_flow
        return story_flow.run(root, a)
    if a.cmd in ("review-board", "apply-reviews"):
        import review_board

        if a.cmd == "review-board":
            return review_board.build(root, a.batch, a.episodes, a.scan, a.cast)
        return review_board.apply(root, a.file)
    if a.cmd in ("review-facts", "recheck", "trim-preview"):
        import review_tools

        if a.cmd == "trim-preview":
            return review_tools.preview(root, a.max_loss, a.protect)
        review_tools.ensure_open(root)
        if a.cmd == "review-facts":
            import fact_review

            return fact_review.record(root, a.shot, a.verdict, a.note)
        return review_tools.recheck(root, a)
    if a.cmd == "store":
        if not a.name and not (root / "store_profile.json").exists():
            raise ValueError("新门店须指定 --name")
        return store_intake.init_store(
            root, a.name or root.name, a.industry, a.feature, a.reason, a.photos
        )
    if a.cmd in ("verify", "deliver"):
        import delivery

        if a.cmd == "verify":
            return delivery.verify(root, a.video.resolve())
        return delivery.deliver(
            root, a.video.resolve(), a.visual, a.content, a.promotion
        )
    if a.cmd == "render":
        from render_ffmpeg import produce

        return produce(root)
    if a.cmd in ("draft", "preview", "package", "jy"):
        import editing

        if a.cmd == "jy":
            if a.action == "prepare":
                result = editing.prepare(root, jianying=True)
                if result.get("error"):
                    result["exit_code"] = 5
                return result
            return editing.jy(root, a.action, a.round)
        return editing.render(root, a.cmd, getattr(a, "output", None))
    if a.cmd == "review-shot":
        import visual_review

        return visual_review.record(root, a.shot, a.verdict, a.note)
    if a.cmd == "pick":
        from frames import pick

        return pick(root, a.shot, a.number)
    if a.cmd == "review":
        return {"pending": store_review.review_store(root)}
    if a.cmd == "approve":
        return gates.approve(root, a.gate, a.note)
    if a.cmd in ("create", "plan") and gates.needed(root, "store"):
        return {"exit_code": 6, "waiting": "approve_store"}
    if a.cmd == "create":
        if a.name in ("", ".", "..") or "/" in a.name or "\\" in a.name:
            raise ValueError("战役名不能包含路径")
        folder = root / "campaigns" / a.name
        if folder.exists():
            raise ValueError("战役已存在，请用 status 续跑")
        creative.brief(a.count, a.points, a.batch_size)
        creative.validate_points(root, a.points)
        campaign.init_campaign(root, a.name, a.count)
        return creative.setup(folder, a.count, a.points, a.batch_size, story_first=a.story_first)
    if a.cmd == "plan":
        return creative.plan_campaign(root, a.ideas)
    if a.cmd in ("batch", "run", "resume"):
        return orchestrator.run(root, a)
    return orchestrator.status(root)


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = dispatch(a)
        code = result.get("exit_code", 0)
    except (
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        IndexError,
        OSError,
        subprocess.SubprocessError,
        SystemExit,
    ) as exc:
        result = {"error": str(exc)}
        code = 2
    if not a.json and a.cmd == "status" and not code:
        print(orchestrator.status_text(result))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=None if a.json else 2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
