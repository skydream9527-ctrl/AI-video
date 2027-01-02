import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

import ffmpeg_path as fp  # noqa: E402
from ffmpeg_path import _candidates, _env_dirs, _expand, _search, find_ffmpeg  # noqa: E402


class FfmpegPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _touch(self, rel: str) -> Path:
        p = self.base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
        return p

    def test_env_dirs_split_on_pathsep(self):
        with mock.patch.dict(os.environ, {"FFMPEG_DIRS": f" {self.base}{os.pathsep} /missing "}, clear=False):
            self.assertEqual(_env_dirs(), [str(self.base), "/missing"])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FFMPEG_DIRS", None)
            self.assertEqual(_env_dirs(), [])

    def test_search_finds_executable_in_nested_dir(self):
        exe = self._touch("tools/bin/ffmpeg.exe")
        self.assertEqual(_search(self.base), [str(exe)])

    def test_search_accepts_file_entry_and_ignores_missing(self):
        exe = self._touch("custom/ffmpeg")
        self.assertEqual(_search(exe), [str(exe)])
        self.assertEqual(_search(self.base / "nope"), [])

    def test_env_globs_are_expanded(self):
        self._touch("JianyingPro/App/ffmpeg.exe")
        pattern = str(self.base / "JianyingPro" / "*")
        self.assertEqual([p.name for p in _expand(pattern)], ["App"])
        self.assertEqual(len(_expand(str(self.base / "missing*"))), 1)

    def test_env_dirs_are_searched_before_builtin_dirs(self):
        exe = self._touch("mine/bin/ffmpeg.exe")
        env = {"FFMPEG": "", "FFMPEG_DIRS": str(self.base / "mine"), "PATH": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            found = list(_candidates())
        # 前两位固定是 FFMPEG 环境变量与 PATH；FFMPEG_DIRS 的结果必须紧跟其后，先于所有内置目录
        self.assertEqual(found[2], str(exe))


class FindFfmpegPriorityTest(unittest.TestCase):
    """回归：2026-12-22 Windows 实机发现显式 FFMPEG 被字典序更大的内置候选覆盖。"""

    def _find(self, candidates, has_x264, legacy=(), no_ass=()):
        fp._probe.cache_clear()
        self.addCleanup(fp._probe.cache_clear)

        def fake_run(args, **_kw):
            from types import SimpleNamespace
            if "-encoders" in args:
                return SimpleNamespace(stdout=" A..... aac \n" + (" V..... libx264 " if has_x264.get(args[0], True) else ""))
            if "-filters" in args:
                return SimpleNamespace(stdout=" .. tile V->V\n" + ("" if args[0] in legacy else " .S xfade VV->V\n")
                                       + ("" if args[0] in no_ass else " .. ass V->V\n"))
            return SimpleNamespace(stdout="" if args[0] in legacy else "   normalize <boolean>")

        with (
            mock.patch("pathlib.Path.is_file", return_value=True),
            mock.patch("pathlib.Path.stat", return_value=os.stat(__file__)),
            mock.patch.object(fp, "_candidates", return_value=list(candidates)),
            mock.patch.object(fp.subprocess, "run", side_effect=fake_run),
        ):
            return find_ffmpeg()

    def test_legacy_path_does_not_hide_modern_tools_install(self):
        self.assertEqual(self._find(["old", "new"], {}, legacy=["old"]), "new")
        self.assertIn(str(fp.LOCALAPPDATA / "AIVideoTools/ffmpeg/bin"), fp.DEFAULT_DIRS)

    def test_explicit_ffmpeg_wins_over_larger_path_string(self):
        # 显式 FFMPEG 路径字典序更小，旧实现按 (bool, path) 倒序会选到 Z: 那份
        explicit = "A:/AIVideoTools/ffmpeg/bin/ffmpeg.exe"
        builtin = "Z:/bilibili/ffmpeg/ffmpeg.exe"
        self.assertEqual(self._find([explicit, builtin], {}), explicit)

    def test_build_that_can_burn_subtitles_is_preferred(self):
        # 正式成片由 ffmpeg 烧字幕，缺 libass 的精简版只作退路
        self.assertEqual(self._find(["slim", "full"], {}, no_ass=["slim"]), "full")
        self.assertEqual(self._find(["slim"], {}, no_ass=["slim"]), "slim")

    def test_x264_capable_candidate_still_wins(self):
        plain = "A:/tools/ffmpeg.exe"
        full = "Z:/tools/ffmpeg.exe"
        self.assertEqual(self._find([plain, full], {plain: False, full: True}), full)
        self.assertEqual(self._find([plain, full], {plain: True, full: False}), plain)

    def test_first_usable_when_none_has_x264(self):
        plain = "A:/tools/ffmpeg.exe"
        other = "Z:/tools/ffmpeg.exe"
        self.assertEqual(self._find([plain, other], {plain: False, other: False}), plain)


if __name__ == "__main__":
    unittest.main()
