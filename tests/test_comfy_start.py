"""Offline coverage for Windows ComfyUI discovery, reuse and cold start."""

import os
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import bridge
import comfy_start as startup

URL = "http://127.0.0.1:8188"
OFF = {"ok": False}
ON = {"ok": True}


class ComfyStartup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        for scope in (patch.object(startup.sys, "platform", "win32"),
                      patch.object(startup, "LOCALAPPDATA", self.base),
                      patch.object(startup.production_guard, "gpu", side_effect=nullcontext),
                      patch.object(startup.time, "sleep")):
            scope.start()
            self.addCleanup(scope.stop)

    def test_online_does_not_touch_processes_or_require_installation(self):
        with patch.object(startup, "launch") as launch, patch.object(startup, "starting") as detect:
            self.assertEqual(startup.ensure(URL, Mock(return_value=ON)), ON)
            self.assertEqual(startup.ensure(URL, Mock(side_effect=[OFF, ON])), ON)
            launch.assert_not_called()
            detect.assert_not_called()

    def test_cold_start_uses_own_environment_shared_paths_and_configured_port(self):
        root = self.base / "ComfyUI (1)/ComfyUI"
        shared = self.base / "共享目录"
        python = root / ".venv/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        (root / "main.py").touch()
        (shared / "models").mkdir(parents=True)
        probe = Mock(side_effect=[OFF, OFF, OFF, ON])
        with (patch.dict(os.environ, COMFYUI_ROOT=str(root), COMFYUI_SHARED=str(shared), PYTHONPATH="unrelated"),
              patch.object(startup.socket, "create_connection", side_effect=ConnectionRefusedError),
              patch.object(startup, "starting", return_value=False),
              patch.object(startup.subprocess, "Popen") as popen):
            popen.return_value.poll.return_value = None
            self.assertEqual(startup.ensure("http://localhost:8190", probe), ON)
            popen.assert_called_once()
            args = popen.call_args.args[0]
            self.assertEqual(args[0], str(python))
            self.assertEqual(args[args.index("--listen")+1], "127.0.0.1")
            self.assertEqual(args[args.index("--port")+1], "8190")
            for name in ("models", "input", "output"):
                self.assertEqual(args[args.index(f"--{name}-directory")+1], str(shared / name))
            self.assertEqual(popen.call_args.kwargs["cwd"], root)
            self.assertNotIn("PYTHONPATH", popen.call_args.kwargs["env"])
            popen.return_value.terminate.assert_not_called()

    def test_waits_for_existing_process_and_never_steals_an_occupied_port(self):
        with (patch.object(startup, "launch") as launch, patch.object(startup, "starting", return_value=True),
              patch.object(startup.socket, "create_connection", side_effect=ConnectionRefusedError)):
            self.assertEqual(startup.ensure(URL, Mock(side_effect=[OFF, OFF, OFF, ON])), ON)
            launch.assert_not_called()
        with (patch.object(startup, "launch") as launch, patch.object(startup.socket, "create_connection"),
              self.assertRaisesRegex(ValueError, "占用程序")):
            startup.ensure(URL, Mock(return_value=OFF), timeout=0)
        launch.assert_not_called()

    def test_remote_and_failed_start_do_not_fall_through_to_generation(self):
        with patch.object(startup, "launch") as launch, self.assertRaisesRegex(ValueError, "COMFYUI_URL"):
            startup.ensure("http://remote:8188", Mock(return_value=OFF))
        launch.assert_not_called()
        with (patch.object(startup.socket, "create_connection", side_effect=ConnectionRefusedError),
              patch.object(startup, "starting", return_value=False),
              patch.object(startup, "launch", return_value=Mock(returncode=1)) as launch,
              self.assertRaisesRegex(ValueError, "comfyui-8188.log")):
            startup.ensure(URL, Mock(return_value=OFF))
        launch.assert_called_once()

    def test_unrelated_server_is_not_comfy(self):
        with patch.object(bridge, "http_get", return_value={"ok": True}):
            self.assertFalse(bridge.comfy_status()["ok"])
