"""在 macOS CI 用應用程式本身的安裝器下載並驗證免安裝工具。"""
from pathlib import Path
import os
import platform
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.services.installer import ToolInstaller


def main():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("Expected macOS arm64")
    stage = Path(sys.argv[1]).resolve()
    stage.mkdir(parents=True, exist_ok=True)
    installer = ToolInstaller(stage)
    installer.set_progress_callback(lambda progress, message: print(message) if progress in (0, 100) else None)
    if not installer.download_yt_dlp() or not installer.download_ffmpeg():
        raise SystemExit("First-run tool download failed")
    tools = [(installer.get_yt_dlp_path(), "--version"), (installer.get_ffmpeg_path(), "-version")]
    # 官方 macOS standalone yt-dlp 是 Mach-O；不要誤測成功的 Python zipapp。
    for path, flag in tools:
        description = subprocess.check_output(["file", "-b", str(path)], text=True)
        print(description)
        if "Mach-O" not in description or "arm64" not in description:
            raise SystemExit(f"Not a native arm64-compatible executable: {path}")
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"):
            env.pop(key, None)
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        subprocess.run([str(path), flag], env=env, check=True, timeout=90)
    # 之後的 source/frozen 測試使用此實際下載的 FFmpeg；工具測試資料不打包。
    with open(os.environ["GITHUB_PATH"], "a", encoding="utf-8") as f:
        f.write(str(installer.ffmpeg_dir) + "\n")
    print("PASS: macOS first-run native yt-dlp and FFmpeg")


if __name__ == "__main__":
    main()
