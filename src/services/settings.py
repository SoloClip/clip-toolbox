"""設定頁的本機元件版本查詢；不連網、不安裝、不下載模型。"""
from __future__ import annotations

import importlib
from importlib import metadata
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VersionPaths:
    yt_dlp: Path
    ffmpeg: Path
    whisper_root: Path
    whisper_runtime: Path
    whisper_models: Path
    separation_model: Path
    separation_name: str
    separation_revision: str
    pyqt_version: str
    qt_version: str


def _existing_file(path):
    try:
        return path.is_file()
    except OSError:
        return False


def _read_executable_version(path, option, pattern, timeout=8):
    """只讀取本機執行檔；使用實際路徑及 DLL 搜尋位置，不跳出命令列視窗。"""
    path = Path(path)
    if not _existing_file(path):
        return "尚未安裝"
    try:
        exe = path.resolve()
        env = os.environ.copy()
        env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
        if platform.system() == "Linux":
            env["LD_LIBRARY_PATH"] = str(exe.parent) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        result = subprocess.run(
            [str(exe), option], cwd=str(exe.parent), env=env,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        output = result.stdout + "\n" + result.stderr
        # 某些 CLI 將版本印到 stderr，但只有符合其版本格式才採用。
        match = re.search(pattern, output, flags=re.I | re.M)
        if match and result.returncode == 0:
            return match.group(1).strip()
        return "已安裝，無法讀取版本"
    except subprocess.TimeoutExpired:
        return "已安裝，版本查詢逾時"
    except (OSError, ValueError) as exc:
        return f"已安裝，無法啟動（{exc}）"


def _find_whisper_exe(folder):
    name = "whisper-cli.exe" if os.name == "nt" else "whisper-cli"
    try:
        return next((p for p in sorted(folder.rglob(name), key=lambda p: (len(p.parts), str(p)))
                     if _existing_file(p)), None)
    except OSError:
        return None


def _whisper_version(paths, backend):
    override = os.environ.get(f"WHISPER_CPP_{backend.upper()}_EXECUTABLE") or os.environ.get("WHISPER_CPP_EXECUTABLE")
    if override:
        exe = Path(shutil.which(override) or override).expanduser()
        if not _existing_file(exe):
            return "指定的執行檔不存在"
        source = "自訂執行檔"
    else:
        exe = _find_whisper_exe(paths.whisper_root / "bin" / "whisper.cpp" / backend)
        source = "隨程式內附" if sys.platform == "darwin" and getattr(sys, "frozen", False) else "手動安裝"
        if not exe and getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
            exe = _find_whisper_exe(Path(sys._MEIPASS) / "bin" / "whisper.cpp" / backend)
            source = "隨程式內附"
        if not exe:
            exe = _find_whisper_exe(paths.whisper_runtime / backend)
            source = f"安裝套件 {paths.whisper_runtime.name}"
        if not exe:
            return f"尚未下載（預定版本 {paths.whisper_runtime.name}）"
    version = _read_executable_version(
        exe, "--version",
        r"(?:whisper(?:[. ]cpp|[- ]cli)?\s+version\s*[:=]?\s*|^\s*version\s*[:=]?\s*)(v?\d+\.\d+(?:\.\d+)?(?:[-+][\w.\-]+)?)\b",
    )
    if version == "已安裝，無法讀取版本" and source == "隨程式內附":
        # 部分上游版 CLI 不支援 --version；以同一建置產生的公告識別版本。
        try:
            notice = (exe.parent / "licenses" / "BUILD-NOTICE.txt").read_text(encoding="utf-8")
            match = re.search(r"^whisper\.cpp (v\d+\.\d+\.\d+)\s*$", notice, re.M)
            if match:
                return f"{match.group(1)}（隨程式內附；建置資訊）"
        except OSError:
            pass
    return f"{version}（{source}）"


def _distribution_version(names):
    for name in names:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        except Exception:
            continue
    return None


def _package_version(dist_names, module_name=None):
    # 打包後可能沒有 dist-info，仍嘗試讀取模組自己的版本。
    value = _distribution_version(dist_names)
    if value:
        return value
    if not module_name:
        return "未隨程式提供版本資訊"
    try:
        module = importlib.import_module(module_name)
        return str(getattr(module, "__version__", None) or "已安裝，未提供版本資訊")
    except ModuleNotFoundError as exc:
        return "未安裝" if exc.name == module_name else f"無法載入（缺少 {exc.name}）"
    except Exception as exc:
        return f"無法載入（{exc}）"


def _ort_versions():
    name = _distribution_version(("onnxruntime-directml", "onnxruntime-gpu", "onnxruntime"))
    try:
        import onnxruntime as ort
        version = str(getattr(ort, "__version__", None) or name or "未提供版本資訊")
        providers = ", ".join(ort.get_available_providers()) or "未偵測到運算後端"
        return version, providers
    except Exception:
        return (f"{name}（無法載入）" if name else "未安裝或無法載入"), "無法取得"


def _whisper_models(paths):
    try:
        models = sorted(p.name.removeprefix("ggml-").removesuffix(".bin")
                        for p in paths.whisper_models.glob("ggml-*.bin")
                        if p.is_file() and not p.name.startswith("ggml-silero-"))
        vad = sorted(p.name.removeprefix("ggml-").removesuffix(".bin")
                     for p in paths.whisper_models.glob("ggml-silero-*.bin") if p.is_file())
        # 存在不等同已驗證完整性，不在版本頁觸發模型雜湊或下載。
        return ("、".join(models) + "（檔案存在）" if models else "尚未下載",
                "、".join(vad) + "（檔案存在）" if vad else "尚未下載")
    except OSError:
        return "無法讀取模型目錄", "無法讀取模型目錄"


def collect_component_versions(paths: VersionPaths) -> list[tuple[str, str]]:
    """供背景執行緒使用。回傳固定順序的名稱和本機版本狀態。"""
    ffprobe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    ffprobe = paths.ffmpeg.with_name(ffprobe_name)
    if not _existing_file(ffprobe):
        system_ffprobe = shutil.which(ffprobe_name)
        if system_ffprobe:
            ffprobe = Path(system_ffprobe)
    whisper_models, vad_version = _whisper_models(paths)
    model_exists = _existing_file(paths.separation_model / "model.onnx")
    sep_version = f"{paths.separation_name} / FP16 · {paths.separation_revision[:12]}"
    sep_version += "（檔案存在）" if model_exists else "（尚未下載）"
    ort, providers = _ort_versions()
    return [
        ("yt-dlp（下載）", _read_executable_version(paths.yt_dlp, "--version", r"^\s*(\d{4}\.\d{2}\.\d{2}(?:[.\-+][\w.\-]+)?)\s*$")),
        ("FFmpeg（剪輯／音訊）", _read_executable_version(paths.ffmpeg, "-version", r"^ffmpeg version\s+(\S+)")),
        ("FFprobe（媒體資訊）", _read_executable_version(ffprobe, "-version", r"^ffprobe version\s+(\S+)")),
        ("Whisper.cpp（Vulkan）", _whisper_version(paths, "vulkan")),
        ("Whisper.cpp（CPU）", _whisper_version(paths, "cpu")),
        ("Whisper 模型", whisper_models),
        ("Silero VAD", vad_version),
        ("語音分離模型", sep_version),
        ("ONNX Runtime", ort),
        ("ONNX 運算後端", providers),
        ("Python", platform.python_version()),
        ("PyQt5", paths.pyqt_version),
        ("Qt", paths.qt_version),
        ("NumPy", _package_version(("numpy",), "numpy")),
        ("OpenCC", _package_version(("opencc-python-reimplemented", "opencc"), "opencc")),
        ("Requests", _package_version(("requests",), "requests")),
        ("PyYAML", _package_version(("PyYAML",), "yaml")),
        ("PyInstaller（打包工具）", _package_version(("pyinstaller",))),
    ]
