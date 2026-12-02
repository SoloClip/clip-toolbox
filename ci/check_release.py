"""執行來源版或解壓後的免安裝版驗收，CI 失敗時回傳非零。"""
from __future__ import annotations

import argparse
import locale
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_test(command, report, cwd, frozen):
    report = report.resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    report.unlink(missing_ok=True)
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    # 子程序標準輸出寫入診斷檔案。
    # 即使在本地、未由 GitHub Actions 啟動，也使用一致的 UTF-8。
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8:backslashreplace"
    if frozen:
        for key in ("PYTHONPATH", "PYTHONHOME", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            env.pop(key, None)
    # 直接將 stdout/stderr 寫入檔案，避免子程序繼承 pipe handle 後，
    # communicate() 即使主程式已結束也無法收到 EOF。
    startup = report.with_suffix(".startup.log")
    output = report.with_suffix(".process.log")
    startup.unlink(missing_ok=True)
    result = None
    timed_out = False
    with output.open("wb") as process_log:
        if os.name == "nt":
            # CI 不應等待 Windows 系統錯誤對話框（例如 DLL 載入失敗）。
            # 子程序會繼承父程序 error mode；啟動後恢復父程序設定。
            import ctypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetErrorMode.restype = ctypes.c_uint
            kernel.SetErrorMode.argtypes = [ctypes.c_uint]
            kernel.SetErrorMode.restype = ctypes.c_uint
            old_mode = kernel.GetErrorMode()
            kernel.SetErrorMode(old_mode | 0x0001 | 0x0002 | 0x8000)
        try:
            process = subprocess.Popen([*map(str, command), "--self-test", str(report)],
                                       cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       stdout=process_log, stderr=subprocess.STDOUT)
        finally:
            if os.name == "nt":
                kernel.SetErrorMode(old_mode)
        try:
            result = process.wait(timeout=300)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == "nt":
                # 清理此測試啟動的 FFmpeg / Whisper 等子程序，不影響其他工作。
                try:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=process_log, stderr=subprocess.STDOUT,
                                   timeout=15, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if process.poll() is None:
                process.kill()
            process.wait(timeout=15)
    for path in (startup, output, report):
        print(f"--- {path.name} ---", flush=True)
        if path.is_file():
            print(path.read_text(encoding="utf-8", errors="replace"), flush=True)
        else:
            print("(not created)", flush=True)
    if timed_out:
        raise SystemExit("Self-test timed out after 300 seconds; see startup/process/self-test logs above.")
    if result != 0:
        detail = f" (0x{result & 0xffffffff:08X})" if os.name == "nt" and result is not None else ""
        raise SystemExit(f"Self-test process failed: {result}{detail}")
    if not report.is_file() or "SELF_TEST_OK" not in report.read_text(encoding="utf-8"):
        raise SystemExit("Self-test report is missing or incomplete")
    print("PASS: process exited successfully and reported SELF_TEST_OK")


def required_windows_crt(machine: str) -> tuple[str, ...]:
    required = ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll")
    # 原生 ARM64 不依賴 x64/ARM64EC 相容層的 vcruntime140_1.dll。
    if machine.lower() not in ("arm64", "aarch64"):
        required += ("vcruntime140_1.dll",)
    return required


def main():
    # GitHub Windows 預設控制台編碼可能無法列印中文報告。
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--source", action="store_true")
    choice.add_argument("--archive", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.source:
        run_test([sys.executable, ROOT / "main.py"], args.report, ROOT, False)
        return

    archive = args.archive.resolve()
    with tempfile.TemporaryDirectory(prefix="VideoToolbox portable ") as folder:
        target = Path(folder) / "中文 解壓路徑"
        target.mkdir()
        if archive.suffix.lower() == ".zip":
            with zipfile.ZipFile(archive) as z:
                if z.testzip() is not None:
                    raise SystemExit("ZIP integrity check failed")
                z.extractall(target)
        elif archive.name.endswith(".tar.gz"):
            with tarfile.open(archive, "r:gz") as t:
                t.extractall(target, filter="data")
        else:
            raise SystemExit("Unsupported archive")
        package = target / "VideoToolbox"
        executable = package / ("VideoToolbox.exe" if os.name == "nt" else "VideoToolbox")
        for path in (executable, package / "assets" / "tool.png",
                     package / "assets" / "LICENSE-tabler-icons.txt"):
            if not path.is_file():
                raise SystemExit(f"Missing package file: {path}")
        if os.name == "nt":
            for name in required_windows_crt(platform.machine()):
                if not (package / name).is_file():
                    raise SystemExit(f"Missing Windows app-local CRT: {name}")
        elif not os.access(executable, os.X_OK):
            raise SystemExit("Portable executable is not executable")

        # 由與專案無關的工作目錄啟動解壓後的實際 EXE/執行檔。
        run_test([executable], args.report, target, True)


if __name__ == "__main__":
    main()
