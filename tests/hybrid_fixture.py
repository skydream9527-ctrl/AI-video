"""Offline stand-in for the single remote inference step."""
import subprocess

from ffmpeg_path import require_ffmpeg


def simulate_seedvr2(src, folder, key):
    output = folder / "mock.mp4"
    subprocess.run([require_ffmpeg(), "-v", "error", "-y", "-i", str(src), "-an",
                    "-vf", "scale=1080:1920", "-c:v", "libx264", "-preset", "ultrafast",
                    str(output)], check=True)
    return output, "mock-prompt"
