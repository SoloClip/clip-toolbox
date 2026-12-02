"""驗證 macOS / Windows ARM64 首次啟動會取得原生工具，並實際執行。"""
from pathlib import Path
import os
import platform
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.services.installer import ToolInstaller


def pe_machine(path):
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise SystemExit(f"Not PE: {path}")
        f.seek(0x3C)
        offset = struct.unpack("<I", f.read(4))[0]
        f.seek(offset)
        if f.read(4) != b"PE\0\0":
            raise SystemExit(f"Invalid PE: {path}")
        return struct.unpack("<H", f.read(2))[0]


def main():
    system, arch = platform.system(), platform.machine().lower()
    if not (system == "Darwin" and arch in ("arm64", "x86_64")
            or system == "Windows" and arch in ("arm64", "aarch64")):
        raise SystemExit(f"Unexpected runner: {system} {arch}")
    stage = Path(sys.argv[1]).resolve()
    stage.mkdir(parents=True, exist_ok=True)
    installer = ToolInstaller(stage)
    installer.set_progress_callback(lambda progress, message: print(message) if progress in (0, 100) else None)
    if not installer.download_yt_dlp() or not installer.download_ffmpeg():
        raise SystemExit("First-run tool download failed")
    tools = [(installer.get_yt_dlp_path(), "--version"), (installer.get_ffmpeg_path(), "-version")]
    if system == "Windows":
        tools.append((installer.ffmpeg_dir / "ffprobe.exe", "-version"))
    for path, flag in tools:
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"):
            env.pop(key, None)
        if system == "Darwin":
            archs = subprocess.check_output(["lipo", "-archs", str(path)], text=True).split()
            if arch not in archs:
                raise SystemExit(f"Not native {arch}: {path}: {archs}")
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        elif pe_machine(path) != 0xAA64:
            raise SystemExit(f"Not native ARM64: {path}")
        subprocess.run([str(path), flag], env=env, check=True, timeout=90)
    with open(os.environ["GITHUB_PATH"], "a", encoding="utf-8") as f:
        f.write(str(installer.ffmpeg_dir) + "\n")
    print(f"PASS: {system} {arch} first-run native tools")


if __name__ == "__main__":
    main()
