"""Start the installed ComfyUI backend only for an offline Windows pilot."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import production_guard
from machine_profile import LOCALAPPDATA, comfy_shared_candidates


def installation():
    override = os.environ.get("COMFYUI_ROOT", "").strip()
    shared = os.environ.get("COMFYUI_SHARED", "").strip()
    candidates = [Path(shared)] if shared else comfy_shared_candidates()
    data = next((p for p in candidates if (p / "models").is_dir()), None)
    roots = [Path("D:/comfyui01/ComfyUI (1)/ComfyUI")]
    if data:
        roots.append(data.parent / "ComfyUI-Installs/ComfyUI/ComfyUI")
    roots += [p.parent / "ComfyUI-Installs/ComfyUI/ComfyUI" for p in comfy_shared_candidates()
              if p.parent.name.lower() == "comfy-desktop"]
    for root in ([Path(override)] if override else roots):
        root = root.expanduser().resolve()
        python = root / ".venv/Scripts/python.exe"
        if (root / "main.py").is_file() and python.is_file():
            if shared and not data:
                raise ValueError("COMFYUI_SHARED 指定的目录下缺少 models")
            return root, python, data.resolve() if data else None
    raise ValueError("未找到 ComfyUI，请将 COMFYUI_ROOT 指向包含 main.py 和 .venv 的安装目录")


def starting(port):
    """A Desktop-launched Python may still be importing torch before binding its port."""
    powershell = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = r"""
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
        ForEach-Object {
            if ($_.CommandLine -match 'ComfyUI.*[\\/\s"]main\.py["\s]*') {
                if ($_.CommandLine -match '--port[=\s]+(\d+)') { $Matches[1] } else { 8188 }
            }
        }
    """
    try:
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                timeout=8, capture_output=True)
        return str(port).encode() in result.stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        return False


def launch(host, port, log):
    root, python, data = installation()
    args = [str(python), "-u", str(root / "main.py"), "--listen", host, "--port", str(port),
            "--disable-auto-launch"]
    if data:
        for folder in ("models", "input", "output"):
            args.extend([f"--{folder}-directory", str(data / folder)])
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__"):
        env.pop(key, None)
    env["VIRTUAL_ENV"] = str(root / ".venv")
    env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
    log.parent.mkdir(parents=True, exist_ok=True)
    print(f"[ComfyUI] 后台启动 {root}，日志 {log}", flush=True)
    with log.open("ab") as stream:
        return subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def ensure(url, probe, timeout=180):
    status = probe()
    if status["ok"]:
        print(f"[ComfyUI] 复用在线服务 {url}", flush=True)
        return status
    endpoint = urlsplit(url)
    if (sys.platform != "win32" or endpoint.scheme != "http" or endpoint.path not in ("", "/")
            or endpoint.hostname not in ("localhost", "127.0.0.1", "::1")
            or endpoint.username is not None or endpoint.query or endpoint.fragment or not endpoint.port):
        raise ValueError("ComfyUI 未响应。仅支持在 Windows 自动启动指定端口的本机 HTTP 后端，请核对 COMFYUI_URL")
    host = "127.0.0.1" if endpoint.hostname == "localhost" else endpoint.hostname
    port = endpoint.port
    log = LOCALAPPDATA / "AIVideoTools/logs" / f"comfyui-{port}.log"
    with production_guard.gpu_stage():
        # Recheck after taking the lock. Never replace or stop an existing listener.
        status = probe()
        if status["ok"]:
            return status
        process = None
        try:
            with socket.create_connection((host, port), timeout=5):
                print(f"[ComfyUI] 端口 {port} 已占用，等候服务就绪，不重复启动。", flush=True)
        except ConnectionRefusedError:
            if starting(port):
                print("[ComfyUI] 已有后端正在启动，等待就绪。", flush=True)
            else:
                process = launch(host, port, log)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = probe()
            if status["ok"]:
                print(f"[ComfyUI] 服务已就绪 {url}", flush=True)
                return status
            if process is not None and process.poll() is not None:
                raise ValueError(f"ComfyUI 启动退出，退出码 {process.returncode}，请查看 {log}")
            time.sleep(2)
        detail = f"请查看 {log}" if process is not None else f"请检查端口 {port} 的占用程序"
        raise ValueError(f"ComfyUI 在 {timeout} 秒内未就绪，{detail}")
