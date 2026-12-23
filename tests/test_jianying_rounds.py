#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剪映分轮需求、提交脚本与导出验收的单元测试（mock 掉剪映 MCP 与 ffmpeg）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import jy_flow  # noqa: E402
import verify_export as vx  # noqa: E402
from edit_plan import build_plan, write_rounds  # noqa: E402
from jy_rounds import FONT_SIZE, PROMPT_LIMIT, build_rounds, check_limits, pick_calibration  # noqa: E402
from test_edit_plan import ASR, DUR, data  # noqa: E402


def _plan(tail_sub: bool = True) -> dict:
    d = data()
    if tail_sub:
        d["tail_subtitle"] = "能送兄弟的澡堂子。"
    return build_plan(d, DUR, ASR, "门头尾卡_720x1280.jpg")


class BuildRoundsTest(unittest.TestCase):
    def setUp(self):
        self.segs = [Path(f"fast_{i:02d}.mp4") for i in (1, 2, 3)]

    def test_four_rounds_with_cumulative_expectations(self):
        rounds = build_rounds(_plan(), "店 · ep", self.segs, None, Path("门头尾卡.jpg"), Path("BGM_a.mp3"))
        self.assertEqual([r["id"] for r in rounds], ["r01", "r02", "r03", "r04"])
        self.assertEqual(rounds[0]["mode"], "new")
        self.assertEqual(len(rounds[0]["attachments"]), 4)
        self.assertIn("不加任何字幕", rounds[0]["prompt"])
        self.assertEqual(len(rounds[1]["expect"]["subtitles"]), 2)
        self.assertEqual(len(rounds[2]["expect"]["subtitles"]), 6)
        self.assertIsNotNone(rounds[2]["expect"]["tail_subtitle"])
        self.assertTrue(rounds[3]["expect"]["bgm"])
        self.assertEqual(rounds[3]["attachments"], [Path("BGM_a.mp3")])
        self.assertIn("不要从素材库另选", rounds[3]["prompt"])
        for r in rounds:
            self.assertLessEqual(len(r["prompt"]), PROMPT_LIMIT)
            if r["id"] in ("r02", "r03"):
                self.assertIn(f"字号 {FONT_SIZE}", r["prompt"])
                self.assertIn("禁止 12", r["prompt"])
            if r["mode"] == "followup":
                self.assertIn("保持不动", r["prompt"])

    def test_calibration_picks_longest_in_time_order(self):
        subs = _plan()["subtitles"]
        calib = pick_calibration(subs)
        self.assertEqual(len(calib), 2)
        self.assertLess(calib[0]["start"], calib[1]["start"])
        longest = max(sum(len(x) for x in s["lines"]) for s in subs)
        self.assertEqual(max(sum(len(x) for x in s["lines"]) for s in calib), longest)

    def test_no_subtitles_skips_subtitle_rounds(self):
        plan = _plan(tail_sub=False)
        plan["subtitles"] = []
        rounds = build_rounds(plan, "p", self.segs, None, None, None)
        self.assertEqual([r["id"] for r in rounds], ["r01", "r04"])
        self.assertIn("从剪映素材库选", rounds[-1]["prompt"])

    def test_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.mp4"
            f.write_bytes(b"x")
            self.assertEqual(check_limits("短", [f]), [])
            errs = check_limits("字" * (PROMPT_LIMIT + 1), [f] * 11 + [Path(tmp) / "none.mp4"])
            self.assertEqual(len(errs), 3)

    def test_write_rounds_uses_attachment_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = []
            for n in ("fast_01.mp4", "fast_02.mp4", "fast_03.mp4", "门头尾卡.jpg"):
                (root / n).write_bytes(b"x")
                files.append(root / n)
            rounds = build_rounds(_plan(), "p", files[:3], None, files[3], None)
            rdir = root / "rounds"
            rdir.mkdir()
            self.assertEqual(write_rounds(rdir, rounds, "p", "ep_01"), [])
            req = json.loads((rdir / "r01_request.json").read_text(encoding="utf-8"))
            self.assertEqual(set(req["attachments"][0]), {"path", "name"})
            self.assertEqual(req["export_title"], "ep_01_r01")
            self.assertTrue((rdir / "index.md").is_file())


class JyFlowTest(unittest.TestCase):
    def _req(self, root: Path, mode: str = "followup") -> dict:
        rdir = root / "proj" / "06_剪映工程" / "rounds"
        rdir.mkdir(parents=True)
        (rdir / "r02_字号校准.md").write_text("加两条字幕", encoding="utf-8")
        path = rdir / "r02_request.json"
        path.write_text(json.dumps({"round": "r02", "title": "字号校准", "mode": mode, "name": "p",
                                    "prompt_file": "r02_字号校准.md", "attachments": [],
                                    "export_title": "ep_r02", "expect": {}}), encoding="utf-8")
        return jy_flow.load_request(path)

    def test_request_ids_are_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._req(Path(tmp))
            ids = {jy_flow.new_request_id(req, "edit") for _ in range(20)}
            self.assertEqual(len(ids), 20)

    def test_followup_resumes_session_and_retries_context_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._req(Path(tmp))
            session = {"projectId": "P1", "hostConversationId": "H1", "tasks": []}
            calls = []

            def fake(tool, args, timeout=180):
                calls.append((tool, args))
                if tool == "get_agent_sessions":
                    return {"context": {"contextVersion": "ctx-1"}, "boundAgentSessionId": "S1"}
                n = sum(1 for t, _ in calls if t == "submit_task")
                return {"code": "agent_context_changed"} if n == 1 else {"status": "accepted", "taskId": "T"}

            with mock.patch.object(jy_flow, "call", side_effect=fake):
                _, res = jy_flow._submit_followup(req, session, "x", [])
            self.assertEqual(res["taskId"], "T")
            ctx_args = [a for t, a in calls if t == "get_agent_sessions"]
            self.assertEqual(len(ctx_args), 2)
            self.assertTrue(ctx_args[0]["resumeBoundSession"])
            submit = [a for t, a in calls if t == "submit_task"][-1]
            self.assertNotIn("name", submit)
            self.assertEqual((submit["agentSessionId"], submit["contextVersion"]), ("S1", "ctx-1"))

    def test_switch_required_stops_for_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._req(Path(tmp), mode="new")
            session = {"tasks": []}
            res = {"status": "blocked", "code": "project_switch_required", "switchFromProjectId": "OLD"}
            with self.assertRaises(SystemExit) as ctx:
                jy_flow._finish(req, session, "rid", res, 10, "new")
            self.assertEqual(ctx.exception.code, 3)
            saved = json.loads(jy_flow.session_path(req).read_text(encoding="utf-8"))
            self.assertEqual(saved["pending_switch"]["round"], "r02")

    def test_export_timeout_poll_reuses_export_id_and_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._req(Path(tmp))
            jy_flow.save_session(req, {"projectId": "P1", "tasks": []})
            video = Path(tmp) / "export.mp4"
            args = mock.Mock(timeout=10)
            with (mock.patch.object(jy_flow, "call", return_value={"status": "running"}) as call,
                  mock.patch.object(jy_flow, "follow", side_effect=[
                      SystemExit(4), {"status": "completed", "videoPath": str(video)}])):
                with self.assertRaises(SystemExit):
                    jy_flow.cmd_export(req, args)
                self.assertIn("pending_export", jy_flow.load_session(req))
                video.write_bytes(b"export")
                jy_flow.cmd_poll(req, args)
                self.assertEqual(call.call_args_list[0], call.call_args_list[1])
            session = jy_flow.load_session(req)
            self.assertNotIn("pending_export", session)
            self.assertEqual(session["exports"][0]["path"], str(video))

    def test_partial_file_not_accepted_during_or_after_failed_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._req(Path(tmp))
            jy_flow.save_session(req, {"projectId": "P1", "tasks": []})
            video = Path(tmp) / "partial.mp4"
            video.write_bytes(b"unfinished")
            args = mock.Mock(timeout=10)
            with mock.patch.object(jy_flow, "call", side_effect=[
                {"status": "running", "videoPath": str(video)},
                {"status": "failed", "videoPath": str(video)},
            ]):
                with self.assertRaises(SystemExit) as error:
                    jy_flow.cmd_export(req, args)
                self.assertEqual(error.exception.code, 4)
                with self.assertRaises(jy_flow.JyError):
                    jy_flow.cmd_poll(req, args)
                self.assertFalse(jy_flow.load_session(req).get("exports"))


class ConfirmSwitchTest(unittest.TestCase):
    """回归：2026-12-22 Windows 实机，切换取消后 session 丢绑定且现场被清。"""

    def _setup(self, tmp: str):
        root = Path(tmp)
        rdir = root / "proj" / "06_剪映工程" / "rounds"
        rdir.mkdir(parents=True)
        (rdir / "r01_画面骨架.md").write_text("搭画面骨架", encoding="utf-8")
        path = rdir / "r01_request.json"
        path.write_text(json.dumps({"round": "r01", "title": "画面骨架", "mode": "new", "name": "p",
                                    "prompt_file": "r01_画面骨架.md", "attachments": [],
                                    "export_title": "ep_r01", "expect": {}}), encoding="utf-8")
        req = jy_flow.load_request(path)
        receipt = {
            "code": "project_switch_required",
            "projectId": "NEW",
            "startup": {"projectId": "NEW"},
            "switchFromProjectId": "OLD",
            "resumeAction": {"tool": "open_project", "arguments": {
                "kind": "editor", "projectId": "NEW", "hostConversationId": "H1",
                "confirmed": True, "switchFromProjectId": "OLD"}},
            "blockedRequest": {"arguments": {"requestId": "rid-1"}},
        }
        session = {"name": "p", "tasks": [], "exports": [], "hostConversationId": "H1",
                   "pending_switch": {"round": "r01", "receipt": receipt}}
        jy_flow.save_session(req, session)
        return req

    def _run(self, req, state, arglog=None):
        calls = []
        states = list(state) if isinstance(state, (list, tuple)) else [state]
        replies = iter(states)

        def fake(tool, args, timeout=180):
            calls.append(tool)
            if arglog is not None:
                arglog.append((tool, dict(args)))
            return {"status": "completed"} if tool == "open_project" else next(replies, states[-1])

        args = type("A", (), {"timeout": 10})()
        with (
            mock.patch.object(jy_flow, "call", side_effect=fake),
            mock.patch.object(jy_flow, "follow", return_value={"status": "completed"}),
            mock.patch.object(jy_flow, "_submit_followup", return_value=("rid", {"status": "completed"})),
            mock.patch.object(jy_flow, "_finish", wraps=jy_flow._finish) as finish,
        ):
            try:
                jy_flow.cmd_confirm_switch(req, args)
                code = 0
            except SystemExit as e:
                code = e.code
        return code, calls, json.loads(jy_flow.session_path(req).read_text(encoding="utf-8")), finish

    def test_cancelled_switch_keeps_pending_and_does_not_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            code, calls, saved, finish = self._run(
                req, {"projectId": "OLD", "error": "project_switch_cancelled"})
            self.assertEqual(code, 3)
            self.assertIn("get_jianying_state", calls)
            self.assertEqual(saved["pending_switch"]["round"], "r01")
            self.assertNotIn("projectId", saved)
            self.assertEqual(saved["tasks"], [])
            finish.assert_not_called()
            from jy_progress import pending
            self.assertEqual(pending(saved)["next"], "manual_switch")
            code, calls, _, _ = self._run(req, {"draftId": "OLD", "ready": True})
            self.assertEqual((code, calls), (3, ["get_jianying_state"]))
            code, calls, saved, _ = self._run(req, {"draftId": "NEW", "ready": True})
            self.assertEqual((code, calls), (0, ["get_jianying_state"]))
            self.assertNotIn("pending_switch", saved)

    def test_conflicting_or_busy_state_is_not_an_empty_editor(self):
        for state in ({"draftId": "THIRD", "projectId": "OLD", "ready": False},
                      {"ready": False, "openingProjectId": "THIRD"},
                      {"projectId": "NEW", "taskSwitch": {"busy": True}},
                      {"draftId": "OLD", "activeTaskId": "OTHER"}):
            with tempfile.TemporaryDirectory() as tmp:
                req = self._setup(tmp)
                code, calls, _, finish = self._run(req, state)
                self.assertEqual((code, calls), (3, ["get_jianying_state"]))
                finish.assert_not_called()

    def test_close_current_project_first_residual_retries_open_project(self):
        """2026-12-23 实机：客户端残留 close_current_project_first，confirm-switch 仍须按 resumeAction 切换。"""
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            arglog = []
            before = {"projectId": "OLD", "error": "close_current_project_first"}
            after = {"projectId": "NEW", "ready": True}
            code, calls, saved, finish = self._run(req, [before, after], arglog)
            self.assertEqual(code, 0)
            self.assertEqual(calls, ["get_jianying_state", "open_project", "get_jianying_state"])
            opened = dict(arglog[1][1])
            self.assertEqual(opened["kind"], "editor")
            self.assertEqual(opened["projectId"], "NEW")
            self.assertEqual(opened["switchFromProjectId"], "OLD")
            self.assertTrue(opened["confirmed"])
            self.assertEqual(saved["projectId"], "NEW")
            self.assertNotIn("pending_switch", saved)
            finish.assert_called_once()

    def test_residual_error_after_manual_switch_does_not_block(self):
        """用户已在剪映手动切到目标工程，残留 error 不该让 confirm-switch 永远失败。"""
        for residual in ("close_current_project_first", "project_switch_cancelled"):
            with self.subTest(residual=residual), tempfile.TemporaryDirectory() as tmp:
                req = self._setup(tmp)
                code, calls, saved, _ = self._run(
                    req, {"projectId": "NEW", "ready": True, "error": residual})
                self.assertEqual(code, 0)
                self.assertEqual(calls, ["get_jianying_state"])
                self.assertEqual(saved["projectId"], "NEW")

    def test_manually_closed_draft_reopens_target_without_switch_args(self):
        """用户按提示手动关闭当前草稿后，普通 open_project 即可，不会误关其他工程。"""
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            arglog = []
            code, calls, saved, finish = self._run(
                req, [{"ready": False, "error": ""}, {"projectId": "NEW", "ready": True}], arglog)
            self.assertEqual(code, 0)
            self.assertEqual(calls, ["get_jianying_state", "open_project", "get_jianying_state"])
            opened = dict(arglog[1][1])
            self.assertEqual(opened, {"kind": "editor", "projectId": "NEW", "hostConversationId": "H1"})
            self.assertEqual(saved["projectId"], "NEW")
            finish.assert_called_once()

    def test_successful_switch_binds_target_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            code, calls, saved, finish = self._run(req, {"projectId": "NEW"})
            self.assertEqual(code, 0)
            self.assertNotIn("open_project", calls)
            self.assertEqual(saved["projectId"], "NEW")
            self.assertNotIn("pending_switch", saved)
            finish.assert_called_once()

    def test_submit_while_blocked_never_creates_another_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            original = jy_flow.load_session(req)
            with mock.patch.object(jy_flow, "call") as call, self.assertRaises(SystemExit) as err:
                jy_flow.cmd_submit(req, mock.Mock(force=True))
            self.assertEqual(err.exception.code, 3)
            self.assertEqual(jy_flow.load_session(req), original)
            call.assert_not_called()

    def test_unknown_or_changed_editor_never_switches(self):
        for state in ({}, {"projectId": "THIRD"}, {"projectId": "NEW", "error": "stale"},
                      {"projectId": "NEW", "ready": False}, {"projectId": "NEW", "draftId": "OLD"}):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                req = self._setup(tmp)
                code, calls, saved, finish = self._run(req, state)
                self.assertEqual(code, 3)
                self.assertEqual(calls, ["get_jianying_state"])
                self.assertIn("pending_switch", saved)
                finish.assert_not_called()

    def test_manual_switch_with_draft_id_binds_without_reopening(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            code, calls, saved, _ = self._run(req, {"draftId": "NEW", "ready": True})
            self.assertEqual((code, saved["projectId"]), (0, "NEW"))
            self.assertEqual(calls, ["get_jianying_state"])

    def test_post_switch_requires_verified_target(self):
        for after in ({}, {"projectId": "OLD"}, {"projectId": "NEW"}):
            with self.subTest(after=after), tempfile.TemporaryDirectory() as tmp:
                req = self._setup(tmp)
                replies = [{"projectId": "OLD"}, {"status": "completed"}, after]
                with (mock.patch.object(jy_flow, "call", side_effect=replies) as call,
                      mock.patch.object(jy_flow, "_submit_followup",
                                        return_value=("rid", {"status": "completed"})) as submit):
                    if after.get("projectId") == "NEW":
                        jy_flow.cmd_confirm_switch(req, mock.Mock(timeout=10))
                        submit.assert_called_once()
                        self.assertNotIn("pending_switch", jy_flow.load_session(req))
                    else:
                        with self.assertRaises(SystemExit) as err:
                            jy_flow.cmd_confirm_switch(req, mock.Mock(timeout=10))
                        self.assertEqual(err.exception.code, 3)
                        submit.assert_not_called()
                        self.assertIn("pending_switch", jy_flow.load_session(req))
                    self.assertEqual(call.call_args_list[1].args[0], "open_project")

    def test_timeout_after_switch_saves_task_for_poll(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            with (mock.patch.object(jy_flow, "call", return_value={"projectId": "NEW"}),
                  mock.patch.object(jy_flow, "_submit_followup",
                                    return_value=("rid", {"status": "accepted", "taskId": "T1"})),
                  mock.patch.object(jy_flow, "follow", side_effect=SystemExit(4)),
                  self.assertRaises(SystemExit)):
                jy_flow.cmd_confirm_switch(req, mock.Mock(timeout=10))
            saved = jy_flow.load_session(req)
            self.assertNotIn("pending_switch", saved)
            self.assertEqual(saved["tasks"][-1]["taskId"], "T1")
            with mock.patch.object(jy_flow, "call") as call, self.assertRaises(SystemExit) as err:
                jy_flow.cmd_submit(req, mock.Mock(force=True))
            self.assertEqual(err.exception.code, 4)
            call.assert_not_called()

    def test_aiv_reports_confirmation_instead_of_generic_failure(self):
        import aiv
        import editing
        import subprocess
        from orchestrator import save

        with tempfile.TemporaryDirectory() as tmp:
            req = self._setup(tmp)
            save(req["_dir"].parent / "edit_plan.json", {"rounds": [{"id": "r01"}]})
            args = aiv.parser().parse_args(["jy", str(req["_project"]), "confirm-switch", "r01"])
            with (mock.patch.object(editing, "current"),
                  mock.patch.object(editing, "tool", side_effect=subprocess.CalledProcessError(3, "jy")),
                  mock.patch("ownership.check")):
                result = aiv.dispatch(args)
            self.assertEqual(result, {"round": "r01", "exit_code": 3, "waiting": "confirm_switch",
                                      "target_project": "NEW", "from_project": "OLD"})


class VerifyExportTest(unittest.TestCase):
    def test_judge_cut(self):
        def rows(ys, difs):
            return [{"t": i / 24, "YAVG": y, "YDIF": d} for i, (y, d) in enumerate(zip(ys, difs))]
        dip = rows([120] * 8 + [10, 12] + [120] * 8, [1] * 18)
        self.assertEqual(vx.judge_cut(dip, 9 / 24)[0], "DIP-TO-BLACK")
        hard = rows([120] * 18, [2] * 9 + [50] + [2] * 8)
        self.assertEqual(vx.judge_cut(hard, 9 / 24)[0], "HARD-CUT")
        dissolve = rows([120] * 18, [2] * 8 + [14, 15, 14, 13] + [2] * 6)
        self.assertEqual(vx.judge_cut(dissolve, 9 / 24)[0], "OK")

    def test_judge_tail(self):
        steady = [{"t": i, "YAVG": 100.0} for i in range(20)]
        self.assertEqual(vx.judge_tail(steady)[0], "OK")
        fading = steady[:15] + [{"t": 15 + i, "YAVG": 100.0 - 15 * i} for i in range(5)]
        self.assertEqual(vx.judge_tail(fading)[0], "UNSTABLE")

    def test_subtitle_pixels_with_and_without_baseline(self):
        w, h = 40, 200
        base = bytearray(b"\x10" * (w * h * 3))
        frame = bytearray(base)
        y0 = int(h * vx.SUB_BAND[0])
        for y in range(y0 + 5, y0 + 30):          # 25 行高的白字块
            for x in range(5, 35):
                frame[(y * w + x) * 3:(y * w + x) * 3 + 3] = bytes(vx.SUB_COLOR)
        n, bands = vx.subtitle_pixels(bytes(frame), None, w, h)
        self.assertEqual(n, 25 * 30)
        self.assertEqual(bands[0][2], 25)
        # 基线里同位置已有白色（如白墙）→ 不计入
        n2, _ = vx.subtitle_pixels(bytes(frame), bytes(frame), w, h)
        self.assertEqual(n2, 0)


if __name__ == "__main__":
    unittest.main()
