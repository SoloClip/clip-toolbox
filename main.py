#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
剪輯工具箱 主程式
Video Downloader & Editor
"""

import sys
import os


# GitHub Actions 與其他重導向管線在 Windows 可能使用 cp1252，
# 須在任何中文日誌（包含 ONNX 預載入）之前設定。
# --windowed 打包的應用程式可能沒有 stdout/stderr；不更動其狀態。
def _configure_console_output():
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            # 保留真實互動式終端機的編碼；管線、檔案及 CI 一律 UTF-8。
            if stream.isatty():
                stream.reconfigure(errors="backslashreplace")
            else:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError, AttributeError, TypeError):
            pass


_configure_console_output()


# Windows：在 Qt 或其他原生 Python 擴充載入前，優先初始化 ONNX Runtime。
# 原始碼模式使用已安裝的系統 CRT；免安裝版使用 PyInstaller 隨附的 CRT。
# 保留 DLL 物件直到程式結束，避免重新找尋到其他版本的同名 DLL。
_ort_crt_handles = []
_ort_preload_error = None
_ort_preloaded = None

if sys.platform == "win32":
    import ctypes

    _ort_frozen = getattr(sys, "frozen", False)
    if _ort_frozen:
        _ort_crt_dir = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        _system_root = os.environ.get("SystemRoot")
        _ort_crt_dir = os.path.join(_system_root, "System32") if _system_root else None

    # 不從 PATH 或目前工作目錄猜測 DLL；也不讓免安裝版強制使用系統舊 DLL。
    _ort_crt_names = ("msvcp140.dll", "msvcp140_1.dll")
    if _ort_crt_dir:
        _ort_crt_paths = [os.path.join(_ort_crt_dir, name) for name in _ort_crt_names]
        if all(os.path.isfile(path) for path in _ort_crt_paths):
            try:
                for _ort_crt_path in _ort_crt_paths:
                    _ort_crt_handles.append(ctypes.WinDLL(_ort_crt_path))
            except OSError as exc:
                if not _ort_frozen and sys.stderr is not None:
                    print(f"[ONNX Runtime] CRT 預載入警告：{exc}", file=sys.stderr)

    try:
        import onnxruntime as _ort_preloaded
    except Exception as exc:
        # 語音分離是選用功能，依賴無法初始化時仍保留下載、剪輯與字幕功能。
        _ort_preload_error = f"{type(exc).__name__}: {exc}"
        if not _ort_frozen and sys.stderr is not None:
            print(f"[ONNX Runtime] 啟動預載入失敗：{_ort_preload_error}", file=sys.stderr)
    else:
        if not _ort_frozen and sys.stdout is not None:
            print(f"[ONNX Runtime] 啟動預載入成功：{getattr(_ort_preloaded, '__version__', '未知版本')}")

import re
import platform
import subprocess
import json
import math
import shutil
import threading
from pathlib import Path
from typing import Tuple
import PyQt5

# 自動設定 Qt 插件路徑（修正 Windows 平台插件找不到的問題）
# PyInstaller 打包後由其執行環境處理
if not getattr(sys, "frozen", False):
    qt_plugin_path = (
        Path(PyQt5.__file__).resolve().parent
        / "Qt5"
        / "plugins"
        / "platforms"
    )

    if qt_plugin_path.is_dir():
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(qt_plugin_path)

# 設定應用程式根目錄
# 打包後以執行檔所在位置為持久的工具及輸出根目錄，而非 _MEIPASS 暫存目錄。
APP_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).parent.resolve()
BIN_DIR = APP_ROOT / "bin"
OUTPUT_DIR = APP_ROOT / "output"
# PyInstaller 的內建資源從 _MEIPASS 讀取，輸出及模型仍保留在 APP_ROOT。
RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", APP_ROOT))
APP_ICON_PATH = RESOURCE_ROOT / "assets" / "tool.png"

# Tabler Icons — Tool (outline)
# Source: https://github.com/tabler/tabler-icons
# Icon: https://tabler.io/icons/icon/tool
# SVG supplied by the project user; ICO, PNG and ICNS converted from that SVG.
#
# MIT License
#
# Copyright (c) 2020-2026 Paweł Kuna
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
# 內建備援圖示；即使 assets 未複製或 PyInstaller 資源載入失敗，仍能使用原圖示。
_EMBEDDED_ICON_PNG = (
    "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"
    "Ker/AaktjUWhb8d4AAAAAElFTkSuQmCC"
)

# 加入專案根目錄到 Python 路徑
sys.path.insert(0, str(APP_ROOT))

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout,
    QLabel, QProgressDialog, QLineEdit, QPushButton, QComboBox, QMessageBox,
    QCheckBox, QHBoxLayout, QFrame, QFileDialog, QProgressBar,
    QSizePolicy, QScrollArea,
    QSlider, QSpinBox, QDoubleSpinBox, QGroupBox, QFormLayout, QPlainTextEdit
)
from PyQt5.QtCore import (
    Qt, QThread, pyqtSignal, pyqtSlot, QSize, QTimer, QRectF, QLineF,
    QSettings, PYQT_VERSION_STR, qVersion,
)
from PyQt5.QtGui import QIcon, QPixmap, QImage, QPainter, QColor, QPen

from src.services.installer import ToolInstaller
from src.services.downloader import (
    VideoDownloader, QualityOption, QUALITY_OPTIONS,
    AUDIO_FORMAT_OPTIONS, DEFAULT_AUDIO_FORMAT, get_audio_format_option,
)
from src.services.editor import VideoEditor, EncoderType, ProcessingDevice, get_gpu_vendor
from src.services.subtitle import (
    SubtitleGenerator, SubtitleConfig, LANGUAGE_OPTIONS, MODEL_OPTIONS, FORMAT_OPTIONS, list_vulkan_devices,
    default_thread_count, parse_prompt_words, parse_replacements,
)
from src.services.separator import (
    AudioSeparator, SeparationConfig, list_directml_adapters,
    MODEL_NAME as SEPARATION_MODEL_NAME, FORMAT_OPTIONS as SEPARATION_FORMAT_OPTIONS,
    WINDOW_OPTIONS as SEPARATION_WINDOW_OPTIONS,
    _MODEL_REVISION as SEPARATION_MODEL_REVISION,
)
from src.services.settings import VersionPaths, collect_component_versions


# 下拉選單樣式：選項反白改成「淺藍底 + 深色字」，不會再出現白字看不到的問題
COMBO_STYLE = """
QComboBox {
    font-size: 14px;
    padding: 5px;
}
QComboBox QAbstractItemView {
    background-color: white;
    color: #222222;
    selection-background-color: #BBDEFB;
    selection-color: #111111;
    outline: 0;
}
QComboBox QAbstractItemView::item {
    min-height: 28px;
    padding-left: 6px;
}
QComboBox QAbstractItemView::item:hover,
QComboBox QAbstractItemView::item:selected {
    background-color: #BBDEFB;
    color: #111111;
}
"""

# 虛擬顯示卡 / 遠端桌面驅動，不應出現在處理設備清單
_VIRTUAL_GPU_KEYWORDS = (
    "microsoft basic", "microsoft remote", "remote display",
    "virtual", "parsec", "indirect display",
)


def _run_command(args, timeout=10) -> str:
    """執行外部指令並回傳標準輸出（失敗回傳空字串，且不會跳出黑色命令列視窗）"""
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            errors="ignore",
            timeout=timeout,
            creationflags=flags,
        )
        return result.stdout if result.returncode == 0 else ""
    except Exception:
        return ""


def _classify_gpu(name: str) -> str:
    """依型號判斷是獨顯或內顯（對應 editor.set_device 使用的字串）"""
    n = name.lower()
    if any(k in n for k in ("nvidia", "geforce", "quadro", "rtx", "gtx")):
        return "discrete_gpu"
    if "intel" in n:
        return "discrete_gpu" if re.search(r"\barc\b", n) else "integrated_gpu"
    if "amd" in n or "radeon" in n:
        # 內顯通常叫 "AMD Radeon(TM) Graphics" / "Radeon 780M"，獨顯有 RX / Pro 等字樣
        if re.search(r"\brx\s*\d|radeon pro|\bvega (56|64)\b", n):
            return "discrete_gpu"
        return "integrated_gpu"
    return "discrete_gpu"


def detect_processors():
    """
    偵測本機所有 GPU 與 CPU。
    回傳 [(kind, 顯示名稱, NVIDIA UUID 或 None), ...]，順序：獨顯 → 內顯 → CPU。
    kind 為 "discrete_gpu" / "integrated_gpu" / "cpu"。
    """
    gpu_names = []
    cpu_name = ""

    if os.name == "nt":
        out = _run_command([
            "powershell", "-NoProfile", "-Command",
            "(Get-CimInstance Win32_VideoController).Name",
        ])
        gpu_names = [line.strip() for line in out.splitlines() if line.strip()]

        out = _run_command([
            "powershell", "-NoProfile", "-Command",
            "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name",
        ])
        cpu_name = out.strip()

    # NVIDIA 顯卡另取得 UUID；不同卡即使型號相同，也能精確傳給 NVENC。
    nvidia_adapters = []
    out = _run_command(["nvidia-smi", "--query-gpu=index,name,uuid", "--format=csv,noheader,nounits"], timeout=5)
    for line in out.splitlines():
        fields = [field.strip() for field in line.split(",", 2)]
        if len(fields) == 3 and fields[0].isdigit() and fields[2].startswith("GPU-"):
            nvidia_adapters.append(tuple(fields))
    if nvidia_adapters:
        gpu_names = [name for name in gpu_names if get_gpu_vendor(name) != "nvidia"]
    elif not gpu_names:
        out = _run_command(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=5)
        gpu_names = [line.strip() for line in out.splitlines() if line.strip()]

    if not cpu_name:
        cpu_name = platform.processor().strip() or "未知 CPU"

    # 過濾虛擬顯示卡
    gpu_names = [
        g for g in gpu_names
        if not any(k in g.lower() for k in _VIRTUAL_GPU_KEYWORDS)
    ]

    gpus = [(_classify_gpu(name), f"GPU: {name}", None) for name in gpu_names]
    for index, name, uuid in sorted(nvidia_adapters, key=lambda item: int(item[0])):
        suffix = f"（NVIDIA 索引 {index}）" if len(nvidia_adapters) > 1 else ""
        gpus.append(("discrete_gpu", f"GPU: {name}{suffix}", uuid))
    gpus.sort(key=lambda item: 0 if item[0] == "discrete_gpu" else 1)

    processors = gpus
    processors.append(("cpu", f"CPU: {cpu_name}", None))
    return processors


def format_video_time(seconds: float, milliseconds: bool = True) -> str:
    """將秒數格式化為 HH:MM:SS.mmm（支援超過 24 小時的影片）。"""
    total_ms = max(0, round(seconds * 1000))
    total_seconds, ms = divmod(total_ms, 1000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    basic = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{basic}.{ms:03d}" if milliseconds else basic


def _media_command(args, timeout=12):
    """背景執行 FFmpeg/FFprobe；Windows 不跳出命令列視窗。"""
    return subprocess.run(
        [str(arg) for arg in args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def get_video_duration(ffmpeg_path, video_path: Path) -> float:
    """優先使用同一套 FFmpeg 的 ffprobe，沒有時從 FFmpeg 讀取時長。"""
    ffmpeg = str(ffmpeg_path or "ffmpeg")
    binary = Path(shutil.which(ffmpeg) or ffmpeg)
    sibling = binary.with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    ffprobe = str(sibling) if sibling.is_file() else shutil.which("ffprobe")
    if ffprobe:
        try:
            result = _media_command([
                ffprobe, "-v", "error", "-select_streams", "V:0",
                "-show_entries", "format=duration:stream=codec_type,duration",
                "-of", "json", str(video_path),
            ])
            if result.returncode == 0:
                info = json.loads(result.stdout)
                streams = info.get("streams", [])
                if not streams:
                    raise ValueError("檔案沒有可用的影片軌道")
                candidates = [info.get("format", {}).get("duration")]
                candidates.extend(stream.get("duration") for stream in streams)
                for raw in candidates:
                    try:
                        duration = float(raw)
                    except (TypeError, ValueError):
                        continue
                    if math.isfinite(duration) and duration > 0:
                        return duration
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
    # 部分 FFmpeg 發行包只有 ffmpeg，未另外附上 ffprobe。
    result = _media_command([ffmpeg, "-hide_banner", "-i", str(video_path)])
    text = result.stderr.decode("utf-8", errors="replace")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match and re.search(r"Stream[^\r\n]*:\s*Video:", text):
        hours, minutes, seconds = map(float, match.groups())
        duration = hours * 3600 + minutes * 60 + seconds
        if math.isfinite(duration) and duration > 0:
            return duration
    raise ValueError("無法讀取影片總長度，請確認影片格式及 FFmpeg 是否已安裝")


# FFmpeg 與 Qt 共用固定的 RGB24 影格規格，不需要 Qt 的 JPEG 或 PNG 解碼插件。
PREVIEW_WIDTH = 640
PREVIEW_HEIGHT = 360
PREVIEW_STRIDE = PREVIEW_WIDTH * 3
PREVIEW_FRAME_BYTES = PREVIEW_STRIDE * PREVIEW_HEIGHT


def preview_image_from_rgb(data: bytes) -> QImage:
    """直接建立 RGB888 QImage，並複製資料以確保 bytes 生命週期安全。"""
    if len(data) != PREVIEW_FRAME_BYTES:
        return QImage()
    return QImage(data, PREVIEW_WIDTH, PREVIEW_HEIGHT,
                  PREVIEW_STRIDE, QImage.Format_RGB888).copy()


def extract_video_thumbnail(ffmpeg_path, video_path: Path, time_offset: float,
                            duration: float):
    """擷取單一 RGB24 影格；使用軟體解碼，與剪輯編碼設備互不影響。"""
    # EOF 本身沒有影格；尾端改取靠近終點的最後一個可用畫面。
    requested = max(0.0, min(time_offset, duration))
    seek = min(requested, max(0.0, duration - min(0.08, duration / 2)))
    candidates = [seek]
    if requested >= duration - 0.5:
        candidates += [max(0.0, seek - 0.4), max(0.0, seek - 1.0)]
    # 先依比例縮放，再以黑邊補齊固定尺寸。直式、橫式影片都不會被拉伸。
    video_filter = (
        f"scale={PREVIEW_WIDTH}:{PREVIEW_HEIGHT}:force_original_aspect_ratio=decrease,"
        f"format=rgb24,pad={PREVIEW_WIDTH}:{PREVIEW_HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
    )
    last_error = ""
    for position in dict.fromkeys(candidates):
        result = _media_command([
            ffmpeg_path or "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-nostdin", "-hwaccel", "none", "-ss", f"{position:.6f}", "-i", str(video_path),
            "-map", "0:V:0", "-an", "-sn", "-dn", "-frames:v", "1",
            "-filter_threads", "1", "-vf", video_filter,
            "-c:v", "rawvideo", "-threads", "1", "-pix_fmt", "rgb24",
            "-f", "rawvideo", "pipe:1",
        ], timeout=8)
        if result.returncode == 0 and len(result.stdout) == PREVIEW_FRAME_BYTES:
            return result.stdout, position
        # 只接受完整的一張影格；保留真正的 FFmpeg 錯誤以供排查。
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        last_error = stderr or (
            f"FFmpeg exit={result.returncode}；RGB 影格長度 {len(result.stdout)} / {PREVIEW_FRAME_BYTES} bytes"
        )
    if last_error:
        print(f"[縮圖] {video_path} @ {requested:.3f}s: {last_error}", flush=True)
    return b"", seek


class ThumbnailPreview(QLabel):
    """縮放視窗時保留縮圖比例；所有繪圖均在 GUI 執行緒進行。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = QPixmap()
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(200)
        self.setMinimumWidth(220)
        self.setMaximumWidth(640)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet("background-color: #18212c; color: #dce7f2; border-radius: 6px;")
        self.reset("請選擇影片")

    def reset(self, message: str):
        self._frame = QPixmap()
        self.clear()
        self.setText(message)

    def set_frame(self, image: QImage):
        self._frame = QPixmap.fromImage(image)
        self._scale_frame()

    def _scale_frame(self):
        if not self._frame.isNull():
            self.setPixmap(self._frame.scaled(
                self.contentsRect().size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale_frame()


class TimelineSlider(QWidget):
    """雙把手剪輯範圍；拖曳、點擊與鍵盤微調皆會更新預覽。"""

    TIME_POS_CHANGED = pyqtSignal(float, float)
    THUMBNAIL_REQUESTED = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._duration = 0.0
        self._start_time = 0.0
        self._end_time = 0.0
        self._active_handle = "start"
        self._dragging = False
        self._drag_offset = 0.0
        self.setFixedHeight(84)
        self.setMinimumWidth(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("影片剪輯時間軸")
        self.setToolTip("拖曳左、右把手；↑/↓ 選擇頭尾，←/→ 微調 0.1 秒（Shift：1 秒，Ctrl：0.001 秒）")
        self.setEnabled(False)

    def set_duration(self, duration: float):
        if self._dragging:
            self.releaseMouse()
        self._dragging = False
        self._drag_offset = 0.0
        self._duration = max(0.0, duration)
        self._start_time = 0.0
        self._end_time = self._duration
        self._active_handle = "start"
        self.setEnabled(self._duration > 0)
        self.TIME_POS_CHANGED.emit(self._start_time, self._end_time)
        self.update()

    def get_times(self) -> Tuple[float, float]:
        return self._start_time, self._end_time

    def _track(self) -> QRectF:
        return QRectF(15.0, 27.0, max(1.0, self.width() - 30.0), 37.0)

    def _time_to_x(self, seconds: float) -> float:
        track = self._track()
        if self._duration <= 0:
            return track.left()
        return track.left() + track.width() * seconds / self._duration

    def _x_to_time(self, x: float) -> float:
        track = self._track()
        return max(0.0, min(self._duration,
                           (x - track.left()) / track.width() * self._duration))

    def _handle_rect(self, handle: str) -> QRectF:
        track = self._track()
        # 左把手向左突出，右把手向右突出，即使選取範圍甚短也能分開操作。
        x = self._time_to_x(self._start_time if handle == "start" else self._end_time)
        return QRectF(x - 12 if handle == "start" else x, track.top() - 4,
                      12, track.height() + 8)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = self._track()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#344456" if self.isEnabled() else "#aeb9c4"))
        p.drawRoundedRect(track, 5, 5)
        if self._duration <= 0:
            p.setPen(QColor("#ffffff"))
            p.drawText(track, Qt.AlignCenter, "選擇影片後即可拖曳剪輯範圍")
            p.end()
            return

        start_x = self._time_to_x(self._start_time)
        end_x = self._time_to_x(self._end_time)
        p.setBrush(QColor("#2583c8"))
        p.drawRect(QRectF(start_x, track.top(), max(0.0, end_x - start_x), track.height()))
        # 刻度依視窗寬度調整，短影片額外顯示小數秒。
        count = max(2, min(8, int(track.width() // 108)))
        for i in range(count + 1):
            t = self._duration * i / count
            x = self._time_to_x(t)
            p.setPen(QPen(QColor("#7891a6"), 1))
            p.drawLine(QLineF(x, track.bottom(), x, track.bottom() + 5))
            p.setPen(QColor("#4b5563"))
            if self._duration < 10:
                label = f"{t:.1f}s"
            else:
                label = format_video_time(t, False)
            w = min(100.0, track.width() / count)
            label_x = min(max(0.0, x - w / 2), self.width() - w)
            p.drawText(QRectF(label_x, 0, w, 23), Qt.AlignCenter, label)

        # 兩端把手、可見的拖曳握把與選取輪廓。
        p.setPen(QPen(QColor("#8ddcff"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(start_x, track.top(), max(0.0, end_x - start_x), track.height()))
        for handle in ("start", "end"):
            rect = self._handle_rect(handle)
            active = handle == self._active_handle
            p.setPen(QPen(QColor("#0b508e"), 1))
            p.setBrush(QColor("#b4ebff" if active else "#f2f8ff"))
            p.drawRoundedRect(rect, 3, 3)
            p.setPen(QPen(QColor("#28516c"), 1.4))
            for offset in (-2.0, 2.0):
                x = rect.center().x() + offset
                p.drawLine(QLineF(x, rect.center().y() - 7, x, rect.center().y() + 7))
        p.end()

    def _selected_time(self) -> float:
        return self._start_time if self._active_handle == "start" else self._end_time

    def _move_active_handle(self, seconds: float):
        # 保證開始 < 結束；超短影片亦可完整選取。
        minimum_span = min(0.001, self._duration)
        # 毫秒精度，並允許精確使用影片終點。
        if seconds < self._duration:
            seconds = round(seconds, 3)
        if self._active_handle == "start":
            self._start_time = max(0.0, min(seconds, self._end_time - minimum_span))
        else:
            self._end_time = min(self._duration, max(seconds, self._start_time + minimum_span))
        self.TIME_POS_CHANGED.emit(self._start_time, self._end_time)
        self.THUMBNAIL_REQUESTED.emit(self._selected_time())
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self._duration <= 0:
            return super().mousePressEvent(event)
        x = event.localPos().x()
        if not self._track().adjusted(-15, -6, 15, 6).contains(event.localPos()):
            return super().mousePressEvent(event)
        self.setFocus(Qt.MouseFocusReason)
        sx = self._time_to_x(self._start_time)
        ex = self._time_to_x(self._end_time)
        left = self._handle_rect("start").contains(event.localPos())
        right = self._handle_rect("end").contains(event.localPos())
        if left and not right:
            self._active_handle = "start"
        elif right and not left:
            self._active_handle = "end"
        else:
            self._active_handle = "start" if abs(x - sx) <= abs(x - ex) else "end"
        anchor = sx if self._active_handle == "start" else ex
        self._dragging = True
        self._drag_offset = x - anchor if left or right else 0.0
        self.setCursor(Qt.SizeHorCursor)
        self.grabMouse()
        if left or right:
            self.THUMBNAIL_REQUESTED.emit(self._selected_time())
            self.update()
        else:
            self._move_active_handle(self._x_to_time(x))
        event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._move_active_handle(self._x_to_time(event.localPos().x() - self._drag_offset))
            event.accept()
        else:
            near = any(self._handle_rect(h).contains(event.localPos()) for h in ("start", "end"))
            self.setCursor(Qt.SizeHorCursor if near else Qt.ArrowCursor)
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self._move_active_handle(self._x_to_time(event.localPos().x() - self._drag_offset))
            self._dragging = False
            self.releaseMouse()
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self._duration > 0 and event.key() in (Qt.Key_Up, Qt.Key_Down):
            self._active_handle = "start" if event.key() == Qt.Key_Up else "end"
            self.THUMBNAIL_REQUESTED.emit(self._selected_time())
            self.update()
            event.accept()
        elif self._duration > 0 and event.key() in (Qt.Key_Left, Qt.Key_Right):
            step = 1.0 if event.modifiers() & Qt.ShiftModifier else (
                0.001 if event.modifiers() & Qt.ControlModifier else 0.1
            )
            self._move_active_handle(self._selected_time() + (step if event.key() == Qt.Key_Right else -step))
            event.accept()
        else:
            super().keyPressEvent(event)


class MainWindow(QMainWindow):
    """主視窗"""

    # 工作執行緒只發送訊號，不直接操作 Qt 介面。
    download_progress_signal = pyqtSignal(float, str, str)
    clip_progress_signal = pyqtSignal(float, str, str)
    subtitle_progress_signal = pyqtSignal(float, str, str)
    separation_progress_signal = pyqtSignal(float, str, str)
    settings_versions_signal = pyqtSignal(object)
    media_ready_signal = pyqtSignal(object)
    thumbnail_ready_signal = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("剪輯工具箱")
        self.resize(900, 650)
        
        # 初始化工具安裝器
        self.installer = ToolInstaller(BIN_DIR)
        
        # 初始化影片下載器
        self.downloader = VideoDownloader(
            yt_dlp_path=self.installer.get_yt_dlp_path(),
            output_dir=OUTPUT_DIR
        )
        
        # 設定進度回調
        self.installer.set_progress_callback(self.on_progress)
        
        # 強制使用佇列連線，讓下載進度在 GUI 主執行緒處理。
        self.download_progress_signal.connect(
            self.on_download_progress, Qt.QueuedConnection
        )
        self.downloader.set_progress_callback(self.download_progress_signal.emit)
        
        # 初始化視訊編輯器
        ffmpeg_path = self.installer.get_ffmpeg_path()
        self.editor = VideoEditor(
            ffmpeg_path=ffmpeg_path,
            output_base_dir=OUTPUT_DIR
        )
        
        # 剪輯進度同樣透過 signal 轉到 GUI 主執行緒
        self.clip_progress_signal.connect(
            self.on_clip_progress, Qt.QueuedConnection
        )
        self.editor.set_progress_callback(self.clip_progress_signal.emit)
        
        # 偵測所有 GPU / CPU 型號（供「處理設備」下拉選單使用）
        self.processors = detect_processors()

        # Whisper.cpp 字幕服務：打包後使用執行檔旁的持久資料夾，不將模型放進暫存 _MEIPASS。
        subtitle_root = APP_ROOT
        self.subtitle = SubtitleGenerator(subtitle_root / "output" / "subtitle", subtitle_root)
        self.subtitle_progress_signal.connect(self.on_subtitle_progress, Qt.QueuedConnection)
        self.subtitle.set_progress_callback(self.subtitle_progress_signal.emit)
        self._subtitle_close_pending = False
        self.separator = AudioSeparator(subtitle_root / "output" / "separation", subtitle_root)
        self.separation_progress_signal.connect(self.on_separation_progress, Qt.QueuedConnection)
        self.separator.set_progress_callback(self.separation_progress_signal.emit)
        
        # 影片預覽：讀取長度及影格均在背景執行，Qt 介面只在主執行緒更新。
        self._source_generation = 0
        self._media_path = None
        self._media_duration = 0.0
        self._clip_running = False
        self._preview_pending = None
        self._preview_active = None
        self._preview_last = None
        self._preview_target_time = None
        self._preview_frame_time = None
        self._source_timer = QTimer(self)
        self._source_timer.setSingleShot(True)
        self._source_timer.setInterval(250)
        self._source_timer.timeout.connect(self._load_video_duration)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(65)
        self._preview_timer.timeout.connect(self._start_thumbnail_worker)
        self.media_ready_signal.connect(self._on_video_duration_ready, Qt.QueuedConnection)
        self.thumbnail_ready_signal.connect(self._on_thumbnail_ready, Qt.QueuedConnection)

        # 跨平台使用者設定檔；即使由 PyInstaller 打包也可在重新開啟後還原。
        self._settings = QSettings(QSettings.IniFormat, QSettings.UserScope, "VideoToolbox", "VideoToolbox")
        self._saved_preferences = {}
        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(180)
        self._settings_timer.timeout.connect(self._save_preferences)
        self._version_query_running = False
        self.settings_versions_signal.connect(self._on_component_versions, Qt.QueuedConnection)

        # 建立 UI
        self.setup_ui()
        self._initialize_preferences()
        
        # 初始化工具
        self.initialize_tools()
    
    def on_progress(self, progress: float, message: str):
        """進度回調函數"""
        # 如果有進度條在顯示，更新它
        if hasattr(self, '_progress_dialog') and self._progress_dialog:
            self._progress_dialog.setValue(int(progress))
            self._progress_dialog.setLabelText(f"{message}")
            QApplication.processEvents()
    
    @pyqtSlot(float, str, str)
    def on_download_progress(self, progress: float, message: str, speed: str):
        """此 Slot 由 GUI 主執行緒執行，安全更新 Qt 元件。"""
        if hasattr(self, 'download_progress_bar') and self.download_progress_bar:
            self.download_progress_bar.setValue(int(progress))
            self.download_progress_label.setText(f"{message} ({speed})")

            if speed in ("完成", "失敗", "取消"):
                self.download_btn.setEnabled(True)
                print(f"[下載] {message}", flush=True)

        # 由 Qt 主事件迴圈正常處理畫面更新，不手動呼叫 processEvents()。
    
    def initialize_tools(self):
        """啟動時檢查 yt-dlp，若有更新則自動安裝官方最新穩定版。"""
        # 使用原本的啟動流程；先完成更新才讓使用者開始下載。
        is_installed = self.installer.check_yt_dlp(check_version=False)
        current_version = self.installer.get_yt_dlp_version() if is_installed else None
        latest_version = self.installer.get_latest_yt_dlp_version()

        if latest_version and (
            not is_installed or self.installer.yt_dlp_update_needed(current_version, latest_version)
        ):
            if current_version:
                title = f"正在更新 yt-dlp：{current_version} → {latest_version}"
            else:
                title = f"正在安裝 yt-dlp {latest_version}..."
            print(title, flush=True)
            updated = self.show_download_dialog(
                title, lambda: self.installer.download_yt_dlp(latest_version)
            )
            if updated:
                self.downloader.yt_dlp_path = self.installer.get_yt_dlp_path()
                print(f"yt-dlp 已更新至 {latest_version}", flush=True)
            else:
                message = (
                    f"yt-dlp 更新失敗，繼續使用原版本 {current_version}。"
                    if current_version else "yt-dlp 安裝或修復失敗，請稍後重新啟動程式。"
                )
                self.download_progress_label.setText(message)
                print(message, flush=True)
        elif latest_version and current_version:
            # 若本機是較新的版本（例如 nightly），不自動降級。
            print(f"yt-dlp 已是目前或較新版本：{current_version}", flush=True)
        elif current_version:
            print(f"無法查詢 yt-dlp 最新版本，繼續使用 {current_version}", flush=True)
        else:
            message = "無法查詢 yt-dlp 官方版本，請檢查網路後重新啟動。"
            self.download_progress_label.setText(message)
            print(message, flush=True)

        # 保留原有 FFmpeg 啟動檢查。
        if not self.installer.check_ffmpeg():
            self.show_download_dialog("正在安裝 FFmpeg...", self.installer.download_ffmpeg)
        else:
            print("FFmpeg 已安裝")

        self.refresh_home_status()

    @pyqtSlot(float, str, str)
    def on_clip_progress(self, progress: float, message: str, detail: str):
        """剪輯進度回調函數"""
        if hasattr(self, 'clip_progress_bar') and self.clip_progress_bar:
            self.clip_progress_bar.setValue(int(progress))
        if hasattr(self, 'clip_status_label') and self.clip_status_label:
            self.clip_status_label.setText(f"{message} {detail}" if detail else message)
        
        if (message in ("完成", "失敗", "取消", "已取消")
                or message.startswith(("剪輯完成", "剪輯失敗", "無法啟動剪輯"))):
            self._clip_running = False
            if hasattr(self, 'clip_start_btn'):
                self._set_clip_available()
        if message.startswith("剪輯失敗：GPU"):
            QMessageBox.warning(self, "GPU 不支援或無法編碼", detail)
    
    def show_download_dialog(self, title: str, download_func):
        """沿用原工具進度對話框，允許傳入指定版本的 yt-dlp 更新函式。"""
        dialog = QProgressDialog(title, "", 0, 100, self)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumWidth(350)
        dialog.setCancelButton(None)
        dialog.setMinimumDuration(0)

        self._progress_dialog = dialog
        try:
            dialog.show()
            QApplication.processEvents()
            result = bool(download_func())
        finally:
            dialog.close()
            self._progress_dialog = None

        if result:
            print("✓ 下載完成")
        else:
            print("✗ 下載失敗")
        return result

    def setup_ui(self):
        """建立使用者介面"""
        tab_widget = QTabWidget()
        
        # 加入分頁
        self.home_tab_widget = self.create_home_tab()
        tab_widget.addTab(self.home_tab_widget, "🏠 首頁")
        tab_widget.addTab(self.create_download_tab(), "📥 下載影片")
        tab_widget.addTab(self.create_edit_tab(), "✂️ 剪輯影片")
        tab_widget.addTab(self.create_subtitle_tab(), "📝 字幕轉錄")
        tab_widget.addTab(self.create_separation_tab(), "🎵 語音分離")
        self.settings_tab_widget = self.create_settings_tab()
        tab_widget.addTab(self.settings_tab_widget, "⚙️ 設定")
        
        self.setCentralWidget(tab_widget)
        tab_widget.currentChanged.connect(self._on_tab_changed)
    
    def refresh_home_status(self):
        """刷新首頁工具狀態顯示"""
        # 移除舊的狀態標籤
        layout = self.home_tab_widget.layout()
        widgets_to_remove = []
        for i in range(layout.count()):
            widget = layout.itemAt(i).widget()
            if widget and isinstance(widget, QLabel) and "工具狀態" in widget.text():
                widgets_to_remove.append(widget)
        
        for widget in widgets_to_remove:
            layout.removeWidget(widget)
            widget.deleteLater()
        
        # 重新檢查工具狀態
        yt_dlp_installed = self.installer.check_yt_dlp(check_version=False)
        ffmpeg_installed = self.installer.check_ffmpeg()
        
        # 只有當工具有問題時才顯示狀態
        if not yt_dlp_installed or not ffmpeg_installed:
            status_lines = ["🔧 工具狀態:"]
            
            if not yt_dlp_installed:
                status_lines.append("  yt-dlp: ❌ 未安裝")
            
            if not ffmpeg_installed:
                status_lines.append("  FFmpeg: ❌ 未安裝")
            
            status = QLabel("\n".join(status_lines))
            status.setAlignment(Qt.AlignLeft)
            status.setStyleSheet("padding: 10px;")
            
            # 在標題之後添加狀態 (標題是第 0 個，插入到第 1 個位置)
            layout.insertWidget(1, status)
    
    def create_home_tab(self):
        """建立首頁"""
        widget = QWidget()
        layout = QVBoxLayout()
        
        title = QLabel("歡迎使用 剪輯工具箱")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 18px; font-weight: bold; padding: 20px;")
        
        layout.addWidget(title)
        
        widget.setLayout(layout)
        return widget
    
    def create_download_tab(self):
        """建立下載影片分頁"""
        widget = QWidget()
        main_layout = QVBoxLayout()
        main_layout.setSpacing(10)
        
        # 標題
        title = QLabel("📥 影片下載工具")
        title.setStyleSheet("font-size: 18px; font-weight: bold; padding: 10px;")
        main_layout.addWidget(title)
        
        # 說明文字
        desc = QLabel("請輸入 YouTube 影片或播放清單網址，選擇下載參數，按下方按鈕開始下載")
        desc.setStyleSheet("color: #666;")
        desc.setWordWrap(True)
        main_layout.addWidget(desc)
        
        # URL 輸入區塊
        url_frame = QFrame()
        url_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        url_layout = QVBoxLayout()
        
        url_label = QLabel("影片 URL:")
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("請貼上 YouTube 影片或播放清單網址...")
        self.url_input.setMinimumHeight(40)
        self.url_input.setStyleSheet("font-size: 14px; padding: 5px;")
        
        # 網址拼圖 - 開啟網址對話框按鈕
        url_button_layout = QHBoxLayout()
        url_button_layout.setContentsMargins(0, 5, 0, 0)
        paste_btn = QPushButton("貼上")
        paste_btn.setToolTip("貼上網址")
        paste_btn.clicked.connect(self.paste_url)
        url_button_layout.addWidget(paste_btn)
        url_button_layout.addStretch()
        
        url_layout.addWidget(url_label)
        url_layout.addWidget(self.url_input)
        url_layout.addLayout(url_button_layout)
        url_frame.setLayout(url_layout)
        main_layout.addWidget(url_frame)
        
        # 畫質選擇區塊
        quality_frame = QFrame()
        quality_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        quality_layout = QVBoxLayout()
        
        quality_label = QLabel("畫質選擇:")
        self.quality_combo = QComboBox()
        for opt in QUALITY_OPTIONS:
            self.quality_combo.addItem(opt.label, opt.value)
        self.quality_combo.setCurrentIndex(0)
        self.quality_combo.setMinimumWidth(300)
        self.quality_combo.setStyleSheet(COMBO_STYLE)
        
        quality_layout.addWidget(quality_label)
        quality_layout.addWidget(self.quality_combo)

        # 只下載音訊：勾選後改用音訊格式，畫質等影片選項不適用
        audio_layout = QHBoxLayout()
        audio_layout.setContentsMargins(0, 5, 0, 0)
        self.cb_audio_only = QCheckBox("只下載音訊")
        self.cb_audio_only.setChecked(False)
        audio_format_label = QLabel("音訊格式:")
        self.audio_format_combo = QComboBox()
        for opt in AUDIO_FORMAT_OPTIONS:
            self.audio_format_combo.addItem(opt.label, opt.value)
        self.audio_format_combo.setCurrentIndex(
            self.audio_format_combo.findData(DEFAULT_AUDIO_FORMAT))
        self.audio_format_combo.setMinimumWidth(220)
        self.audio_format_combo.setStyleSheet(COMBO_STYLE)
        audio_layout.addWidget(self.cb_audio_only)
        audio_layout.addSpacing(20)
        audio_layout.addWidget(audio_format_label)
        audio_layout.addWidget(self.audio_format_combo)
        audio_layout.addStretch()
        quality_layout.addLayout(audio_layout)

        quality_frame.setLayout(quality_layout)
        main_layout.addWidget(quality_frame)
        
        # 下載位置區塊
        location_frame = QFrame()
        location_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        location_layout = QHBoxLayout()
        
        location_label = QLabel("下載位置:")
        self.location_input = QLineEdit(str(OUTPUT_DIR / "downloads"))
        self.location_input.setReadOnly(True)
        browse_btn = QPushButton("瀏覽...")
        browse_btn.setFixedWidth(80)
        browse_btn.clicked.connect(self.browse_location)
        
        open_folder_btn = QPushButton("開啟下載資料夾")
        open_folder_btn.clicked.connect(self.open_download_folder)
        
        location_layout.addWidget(location_label)
        location_layout.addWidget(self.location_input)
        location_layout.addWidget(browse_btn)
        location_layout.addWidget(open_folder_btn)
        location_frame.setLayout(location_layout)
        main_layout.addWidget(location_frame)
        
        # 進階選項勾選框
        advanced_frame = QFrame()
        advanced_layout = QVBoxLayout()
        advanced_layout.setSpacing(5)
        
        advanced_label = QLabel("進階選項:")
        advanced_label.setStyleSheet("font-weight: bold;")
        
        # 勾選框容器
        checkbox_container = QWidget()
        checkbox_layout = QHBoxLayout()
        checkbox_layout.setSpacing(20)
        
        self.cb_writethumbnail = QCheckBox("下載並嵌入縮圖")
        self.cb_writethumbnail.setChecked(True)
        
        self.cb_avoid_vp09 = QCheckBox("避免 VP09 編碼")
        self.cb_avoid_vp09.setChecked(True)
        self.cb_avoid_vp09.setToolTip("部分剪輯軟體無法很好支援VP09影片")
        
        self.cb_retries = QCheckBox("自動重試")
        self.cb_retries.setChecked(True)
        
        self.cb_merge_format = QCheckBox("合併格式 (mp4)")
        self.cb_merge_format.setChecked(True)
        
        checkbox_layout.addWidget(self.cb_writethumbnail)
        checkbox_layout.addWidget(self.cb_avoid_vp09)
        checkbox_layout.addWidget(self.cb_retries)
        checkbox_layout.addWidget(self.cb_merge_format)
        checkbox_layout.addStretch()
        checkbox_container.setLayout(checkbox_layout)
        
        advanced_layout.addWidget(advanced_label)
        advanced_layout.addWidget(checkbox_container)
        advanced_frame.setLayout(advanced_layout)
        main_layout.addWidget(advanced_frame)

        # 還原記憶設定時 setChecked／setCurrentIndex 也會觸發，介面狀態保持一致
        self.cb_audio_only.toggled.connect(self.update_download_mode_ui)
        self.audio_format_combo.currentIndexChanged.connect(self.update_download_mode_ui)
        self.update_download_mode_ui()
        
        # 下載按鈕
        self.download_btn = QPushButton("開始下載")
        self.download_btn.setStyleSheet("""
            QPushButton {
                background-color: #2196F3;
                color: white;
                font-size: 16px;
                font-weight: bold;
                padding: 10px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #1976D2;
            }
            QPushButton:disabled {
                background-color: #cccccc;
            }
        """)
        self.download_btn.setMinimumHeight(50)
        self.download_btn.clicked.connect(self.start_download)
        
        # 進度條
        self.download_progress_bar = QProgressBar()
        self.download_progress_bar.setRange(0, 100)
        self.download_progress_bar.setValue(0)
        self.download_progress_bar.setTextVisible(True)
        
        self.download_progress_label = QLabel("")
        self.download_progress_label.setStyleSheet("color: #666;")
        
        # 停止按鈕
        self.stop_btn = QPushButton("停止下載")
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #f44336;
                color: white;
                font-size: 14px;
                padding: 8px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #d32f2f;
            }
        """)
        self.stop_btn.setFixedHeight(40)
        self.stop_btn.clicked.connect(self.stop_download)
        
        # 將所有元素放入主布局
        main_layout.addWidget(self.download_btn)
        main_layout.addWidget(self.download_progress_bar)
        main_layout.addWidget(self.download_progress_label)
        main_layout.addWidget(self.stop_btn)
        
        widget.setLayout(main_layout)
        
        return widget
    
    def paste_url(self):
        """貼上網址到輸入框"""
        clipboard = QApplication.clipboard()
        if clipboard.mimeData().hasText():
            self.url_input.setText(clipboard.text())
    
    def browse_location(self):
        """瀏覽下載位置"""
        current_path = self.location_input.text()
        directory = QFileDialog.getExistingDirectory(
            self,
            "選擇下載位置",
            current_path if os.path.exists(current_path) else str(OUTPUT_DIR / "downloads")
        )
        if directory:
            self.location_input.setText(directory)
            # 更新下載器的目錄
            self.downloader.set_output_dir(Path(directory))
    
    def open_download_folder(self):
        """開啟下載資料夾"""
        try:
            self.downloader.open_download_dir()
        except Exception as e:
            print(f"開啟資料夾失敗: {e}")
    
    def start_download(self):
        """開始下載"""
        url = self.url_input.text().strip()
        if not url:
            self.download_progress_label.setText("請先輸入影片網址")
            return

        # 檢查 URL 是否有效
        if not url.startswith(("http://", "https://")):
            self.download_progress_label.setText("請輸入有效的 HTTP 或 HTTPS 網址")
            return
        
        # 更新下載器配置
        self.update_downloader_config()
        
        # 更新下載位置
        download_dir = Path(self.location_input.text())
        if not download_dir.exists():
            download_dir.mkdir(parents=True, exist_ok=True)
        self.downloader.set_output_dir(download_dir)
        
        # 禁用下載按鈕
        self.download_btn.setEnabled(False)
        
        # 開始下載 (使用 exe 方式以支援即時進度顯示)
        success = self.downloader.download_with_exe(url)
        if success:
            print(f"開始下載: {url}")
            self.download_progress_bar.setValue(0)
            self.download_progress_label.setText("正在準備下載...")
        else:
            print("下載失敗，請檢查 yt-dlp 是否已安裝")
            self.download_btn.setEnabled(True)
    
    def update_download_mode_ui(self, *args):
        """依「只下載音訊」切換可用選項；勾選狀態本身不變，取消勾選後即恢復。"""
        audio_only = self.cb_audio_only.isChecked()
        audio = get_audio_format_option(self.audio_format_combo.currentData())
        self.audio_format_combo.setEnabled(audio_only)
        for widget in (self.quality_combo, self.cb_avoid_vp09, self.cb_merge_format):
            widget.setEnabled(not audio_only)
        self.cb_writethumbnail.setEnabled(not audio_only or audio.supports_thumbnail)

    def update_downloader_config(self):
        """更新下載器配置"""
        # 取得選中的畫質
        quality_index = self.quality_combo.currentIndex()
        self.downloader.selected_quality = self.quality_combo.itemData(quality_index)

        # 只下載音訊
        self.downloader.audio_only = self.cb_audio_only.isChecked()
        self.downloader.audio_format = self.audio_format_combo.currentData() or DEFAULT_AUDIO_FORMAT

        # 更新勾選框狀態
        self.downloader.checkboxes = {
            "writethumbnail": self.cb_writethumbnail.isChecked(),
            "avoid_vp09": self.cb_avoid_vp09.isChecked(),
            "retries": self.cb_retries.isChecked(),
            "merge_output_format": self.cb_merge_format.isChecked(),
        }
    
    def stop_download(self):
        """停止下載"""
        if self.downloader.is_downloading():
            self.downloader.stop_download()
            print("正在停止下載...")
            self.download_btn.setEnabled(True)
            self.download_progress_label.setText("已停止下載")
    
    def get_source_path(self):
        """取得來源影片路徑 (沒有輸入時回傳 None)；會自動去掉「複製為路徑」帶的引號"""
        text = self.source_input.text().strip().strip('"')
        return Path(text) if text else None
    
    def _set_clip_available(self):
        """需確認已完成影片長度讀取、來源未變更且剪輯尚未執行。"""
        ready = self._media_duration > 0 and self._media_path == self.get_source_path()
        self.clip_start_btn.setEnabled(ready and not self._clip_running)

    def on_source_changed(self, _text: str):
        """輸入來源變更時清空舊影格及時間軸，非同步讀取新影片。"""
        self._source_generation += 1
        self._media_path = None
        self._media_duration = 0.0
        self._source_timer.stop()
        self._preview_timer.stop()
        self._preview_pending = None
        self._preview_last = None
        self._preview_frame_time = None
        self._preview_target_time = None
        self.timeline.set_duration(0.0)
        self.thumbnail_view.reset("請選擇影片")
        self.thumbnail_time_label.setText("預覽時間：—")
        self._set_clip_available()
        path = self.get_source_path()
        try:
            valid = bool(path and path.is_file())
        except OSError:
            valid = False
        if valid:
            self.thumbnail_view.reset("正在讀取影片資訊…")
            if not self._clip_running:
                self.clip_status_label.setText("正在讀取影片總長度…")
            self._source_timer.start()
        elif not self._clip_running:
            self.clip_status_label.setText("請選擇有效的影片檔案" if path else "請選擇來源影片")

    def _load_video_duration(self):
        generation = self._source_generation
        path = self.get_source_path()
        if path is None:
            return
        ffmpeg = self.installer.get_ffmpeg_path()

        def worker():
            try:
                duration = get_video_duration(ffmpeg, path)
                result = (generation, path, duration, "")
            except Exception as exc:
                result = (generation, path, 0.0, str(exc))
            try:
                self.media_ready_signal.emit(result)
            except RuntimeError:
                pass  # 視窗已經關閉

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_video_duration_ready(self, result):
        generation, path, duration, error = result
        if generation != self._source_generation or path != self.get_source_path():
            return
        if duration <= 0:
            self.thumbnail_view.reset("無法載入影片")
            self.thumbnail_time_label.setText("預覽時間：—")
            if not self._clip_running:
                self.clip_status_label.setText(f"⚠ {error or '無法讀取影片'}")
            return
        self._media_path = path
        self._media_duration = duration
        self.timeline.set_duration(duration)
        self.thumbnail_view.reset("正在擷取第一個畫面…")
        if not self._clip_running:
            self.clip_status_label.setText("就緒：請拖曳時間軸頭尾")
        self._set_clip_available()
        self._queue_thumbnail(0.0)

    @pyqtSlot(float, float)
    def _on_timeline_changed(self, start: float, end: float):
        self.trim_start_label.setText(f"開始  {format_video_time(start)}")
        self.trim_end_label.setText(f"結束  {format_video_time(end)}")
        self.trim_length_label.setText(f"剪輯長度  {format_video_time(max(0.0, end - start))}")
        self.trim_duration_label.setText(f"影片總長度  {format_video_time(self._media_duration)}")

    def _show_preview_time(self, error: str = ""):
        target = self._preview_target_time
        frame = self._preview_frame_time
        if target is None:
            self.thumbnail_time_label.setText("預覽時間：—")
        elif error:
            self.thumbnail_time_label.setText(f"預覽 {format_video_time(target)}：{error}")
        elif frame is None:
            self.thumbnail_time_label.setText(f"正在載入 {format_video_time(target)} …")
        elif self._preview_active is not None or self._preview_pending is not None:
            self.thumbnail_time_label.setText(
                f"目前畫面 {format_video_time(frame)} ｜ 正在預覽 {format_video_time(target)} …"
            )
        else:
            self.thumbnail_time_label.setText(f"預覽位置 {format_video_time(target)} ｜ 畫面位置 {format_video_time(frame)}")

    @pyqtSlot(float)
    def _queue_thumbnail(self, time_offset: float):
        """移動中更新最新目標；同時最多啟動一個縮圖工作，不累積過時請求。"""
        if self._media_path is None or self._media_duration <= 0:
            return
        time_offset = max(0.0, min(time_offset, self._media_duration))
        request = (self._source_generation, self._media_path,
                   time_offset, self._media_duration)
        self._preview_target_time = time_offset
        if request == self._preview_active:
            self._preview_pending = None
        elif request == self._preview_last and self._preview_active is None:
            self._preview_pending = None
        else:
            self._preview_pending = request
        self._show_preview_time()
        if (self._preview_pending is not None and self._preview_active is None
                and not self._preview_timer.isActive()):
            self._preview_timer.start()

    def _start_thumbnail_worker(self):
        if self._preview_active is not None or self._preview_pending is None:
            return
        request = self._preview_pending
        self._preview_pending = None
        generation, path, time_offset, duration = request
        if generation != self._source_generation:
            return
        self._preview_active = request
        ffmpeg = self.installer.get_ffmpeg_path()

        def worker():
            try:
                data, actual_time = extract_video_thumbnail(ffmpeg, path, time_offset, duration)
                result = (request, data, actual_time, "" if data else "找不到此位置的影片畫面")
            except Exception as exc:
                print(f"[縮圖] {path} @ {time_offset:.3f}s: {exc}", flush=True)
                result = (request, b"", time_offset, str(exc))
            try:
                self.thumbnail_ready_signal.emit(result)
            except RuntimeError:
                pass  # 視窗已經關閉

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_thumbnail_ready(self, result):
        request, data, actual_time, error = result
        if request != self._preview_active:
            return
        self._preview_active = None
        if request[0] == self._source_generation:
            image = preview_image_from_rgb(data)
            if not image.isNull():
                self.thumbnail_view.set_frame(image)
                self._preview_frame_time = actual_time
                self._preview_last = request
                if self._preview_pending == request:
                    self._preview_pending = None
            else:
                error = error or "RGB 影格資料不完整"
                if data:
                    print(f"[縮圖] RGB 資料長度 {len(data)} / {PREVIEW_FRAME_BYTES} bytes", flush=True)
                if self._preview_frame_time is None and self._preview_pending is None:
                    self.thumbnail_view.reset("無法擷取影片縮圖")
            self._show_preview_time(error if self._preview_pending is None else "")
        if self._preview_pending is not None:
            self._preview_timer.start()

    def _has_cuda(self) -> bool:
        """檢查是否具有 CUDA 支持"""
        try:
            result = subprocess.run(
                ["nvidia-smi"],
                capture_output=True,
                timeout=5
            )
            return result.returncode == 0
        except:
            return False
    
    def browse_output_folder(self):
        """瀏覽輸出資料夾"""
        current = Path(self.output_path_input.text())
        directory = QFileDialog.getExistingDirectory(
            self,
            "選擇輸出資料夾",
            str(current if current.is_dir() else OUTPUT_DIR / "clips")
        )
        if directory:
            self.output_path_input.setText(directory)
    
    def browse_source_file(self):
        """瀏覽來源影片檔案"""
        filters = "影片檔案 (*.mp4 *.avi *.mov *.mkv *.flv *.wmv *.webm);;All Files (*)"
        
        # 預設開啟目前輸入路徑所在的資料夾，沒有的話開啟下載資料夾
        start_dir = str(OUTPUT_DIR / "downloads")
        current = self.get_source_path()
        if current and current.parent.exists():
            start_dir = str(current.parent)
        
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "選擇來源影片檔案",
            start_dir,
            filters
        )
        if file_path:
            video_path = Path(file_path)
            
            # 填入路徑輸入框，並讓游標回到最左邊 (長路徑也從開頭顯示)
            self.source_input.setText(str(video_path))
            self.source_input.setCursorPosition(0)
            
            # 媒體資訊會由來源輸入框變更事件讀取，剪輯器在開始剪輯時再設定來源。
            # 新增影片到下載列表
            self.editor.add_downloaded_video(video_path)
    
    def open_output_folder(self):
        """開啟目前設定的剪輯輸出資料夾。"""
        try:
            folder = Path(self.output_path_input.text())
            folder.mkdir(parents=True, exist_ok=True)
            if platform.system() == "Windows":
                os.startfile(str(folder))
            else:
                subprocess.Popen(["open" if platform.system() == "Darwin" else "xdg-open", str(folder)])
        except Exception as exc:
            QMessageBox.warning(self, "無法開啟資料夾", str(exc))

    def start_clip(self):
        """開始剪輯"""
        # 取得來源檔案
        source_path = self.get_source_path()
        if source_path is None:
            self.clip_status_label.setText("⚠ 請先選擇來源影片")
            return
        
        if not source_path.is_file():
            self.clip_status_label.setText("⚠ 來源檔案不存在")
            return
        
        if self._media_path != source_path or self._media_duration <= 0:
            self.clip_status_label.setText("⚠ 請等待影片資訊讀取完成")
            return
        if self._clip_running or self.editor.is_processing():
            return
        start_time, end_time = self.timeline.get_times()
        if not (0 <= start_time < end_time <= self._media_duration):
            self.clip_status_label.setText("⚠ 請選擇有效的剪輯範圍")
            return

        # 設定剪輯參數
        self.editor.set_source_file(source_path)
        self.editor.set_encoder(self.encoder_combo.currentData())
        
        # 以下拉選單選中的實際設備為唯一依據，剪輯不自動更換 GPU 或 CPU。
        device = self.device_combo.currentData()
        name = self.device_combo.currentText()
        gpu_uuid = self.device_combo.currentData(Qt.UserRole + 1)
        if device not in ("cpu", "discrete_gpu", "integrated_gpu"):
            detail = "請先選擇處理設備（GPU 或 CPU）。"
            self.clip_status_label.setText(detail)
            QMessageBox.warning(self, "未選擇處理設備", detail)
            return
        if device != "cpu":
            # NVIDIA UUID 可精確指定顯示卡。其他同廠牌多張卡若無法辨識
            vendor = get_gpu_vendor(name)
            same_vendor = sum(1 for i in range(self.device_combo.count())
                              if self.device_combo.itemData(i) != "cpu"
                              and get_gpu_vendor(self.device_combo.itemText(i)) == vendor)
            if same_vendor > 1 and not gpu_uuid:
                detail = f"無法使用 {name} 輸出，請選擇其他 GPU 或使用 CPU。"
                self.clip_status_label.setText(detail)
                QMessageBox.warning(self, "GPU 不支援", detail)
                return
        self.editor.set_device(device, name, gpu_uuid if device != "cpu" else None)

        # 設定時間
        self.editor.config.start_time = start_time
        self.editor.config.end_time = end_time
        
        # 設定輸出路徑
        output_path = Path(self.output_path_input.text())
        output_path.mkdir(parents=True, exist_ok=True)
        output_filename = f"clip_{source_path.stem}.mp4"
        self.editor.set_output_path(output_path / output_filename)
        
        # 停用按鈕
        self._clip_running = True
        self.clip_start_btn.setEnabled(False)
        self.clip_status_label.setText("正在輸出...")
        
        # 開始剪輯
        try:
            success = self.editor.start_clip()
        except Exception as exc:
            self._clip_running = False
            self.clip_status_label.setText(f"❌ 啟動失敗：{exc}")
            self._set_clip_available()
            return
        if not success:
            self._clip_running = False
            self.clip_status_label.setText("❌ 啟動失敗")
            self._set_clip_available()
    
    def create_edit_tab(self):
        """建立剪輯影片分頁"""
        widget = QWidget()
        main_layout = QVBoxLayout()
        main_layout.setSpacing(10)
        
        # 標題
        title = QLabel("✂️ 影片剪輯工具")
        title.setStyleSheet("font-size: 18px; font-weight: bold; padding: 10px;")
        main_layout.addWidget(title)
        
        # 說明文字
        desc = QLabel("選擇來源影片，拖曳時間軸頭尾，預覽並剪輯選取區段")
        desc.setStyleSheet("color: #666;")
        desc.setWordWrap(True)
        main_layout.addWidget(desc)
        
        # 來源檔案選擇區塊 (路徑輸入框 + 瀏覽按鈕，與下載位置同樣式)
        source_frame = QFrame()
        source_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        source_layout = QHBoxLayout()
        
        source_label = QLabel("來源影片:")
        self.source_input = QLineEdit()
        self.source_input.setPlaceholderText("請輸入或瀏覽影片檔案路徑...")
        self.source_input.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.source_input.setMinimumHeight(40)
        self.source_input.setStyleSheet("font-size: 14px; padding: 5px;")
        
        browse_btn = QPushButton("瀏覽...")
        browse_btn.setFixedWidth(80)
        browse_btn.clicked.connect(self.browse_source_file)
        
        source_layout.addWidget(source_label)
        source_layout.addWidget(self.source_input)
        source_layout.addWidget(browse_btn)
        source_frame.setLayout(source_layout)
        main_layout.addWidget(source_frame)
        
        # 影片預覽與雙把手時間軸
        thumbnail_frame = QFrame()
        thumbnail_frame.setStyleSheet("QFrame {background-color: #f5f5f5; border-radius: 5px;}")
        thumbnail_layout = QVBoxLayout(thumbnail_frame)
        thumbnail_layout.setSpacing(6)

        thumbnail_header = QHBoxLayout()
        thumbnail_label = QLabel("影片預覽與剪輯範圍")
        thumbnail_label.setStyleSheet("font-weight: bold; color: #1f2937;")
        self.trim_duration_label = QLabel("影片總長度  00:00:00.000")
        self.trim_duration_label.setStyleSheet("color: #4b5563;")
        thumbnail_header.addWidget(thumbnail_label)
        thumbnail_header.addStretch()
        thumbnail_header.addWidget(self.trim_duration_label)
        thumbnail_layout.addLayout(thumbnail_header)

        self.thumbnail_view = ThumbnailPreview()
        preview_row = QHBoxLayout()
        preview_row.addStretch(1)
        preview_row.addWidget(self.thumbnail_view, 4)
        preview_row.addStretch(1)
        thumbnail_layout.addLayout(preview_row)
        self.thumbnail_time_label = QLabel("預覽時間：—")
        self.thumbnail_time_label.setAlignment(Qt.AlignCenter)
        self.thumbnail_time_label.setStyleSheet("color: #526070; font-size: 12px;")
        self.thumbnail_time_label.setWordWrap(True)
        thumbnail_layout.addWidget(self.thumbnail_time_label)

        self.timeline = TimelineSlider()
        thumbnail_layout.addWidget(self.timeline)

        self.trim_start_label = QLabel("開始  00:00:00.000")
        self.trim_end_label = QLabel("結束  00:00:00.000")
        self.trim_length_label = QLabel("剪輯長度  00:00:00.000")
        for label in (self.trim_start_label, self.trim_end_label, self.trim_length_label):
            label.setStyleSheet("color: #174b78; font-weight: bold; font-size: 12px;")
        time_values = QHBoxLayout()
        time_values.addWidget(self.trim_start_label)
        time_values.addStretch()
        time_values.addWidget(self.trim_length_label)
        time_values.addStretch()
        time_values.addWidget(self.trim_end_label)
        thumbnail_layout.addLayout(time_values)

        timeline_hint = QLabel("拖曳左側把手設定開始，右側把手設定結束。藍色為保留區段；← / → 可微調 0.1 秒。")
        timeline_hint.setStyleSheet("color: #526070; font-size: 12px;")
        timeline_hint.setWordWrap(True)
        thumbnail_layout.addWidget(timeline_hint)
        main_layout.addWidget(thumbnail_frame)
        self.timeline.TIME_POS_CHANGED.connect(self._on_timeline_changed)
        self.timeline.THUMBNAIL_REQUESTED.connect(self._queue_thumbnail)

        # 處理設備 (左) 與 編碼器選擇 (右) 並排
        device_encoder_layout = QHBoxLayout()
        device_encoder_layout.setSpacing(10)
        
        # ---- 處理設備 (左邊) ----
        device_frame = QFrame()
        device_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        device_layout = QVBoxLayout()
        
        device_label = QLabel("處理設備:")
        device_label.setStyleSheet("font-weight: bold;")
        
        # 設備下拉選單是唯一的設備設定。每次開啟程式先選擇 GPU0；
        # 只有沒有任何 GPU 時才預設 CPU。選單始終可用，CPU 與 GPU 可直接切換。
        self.device_combo = QComboBox()
        gpu_number = 0
        gpu0_index = -1
        cpu_index = -1
        for processor in self.processors:
            kind, name, *metadata = processor
            index = self.device_combo.count()
            if kind == "cpu":
                if cpu_index < 0:
                    cpu_index = index
                label = name
            else:
                if gpu_number == 0:
                    gpu0_index = index
                model = name.removeprefix("GPU:").strip()
                label = f"GPU{gpu_number}: {model}"
                gpu_number += 1
            self.device_combo.addItem(label, kind)
            if metadata and metadata[0]:
                self.device_combo.setItemData(index, metadata[0], Qt.UserRole + 1)
        self.device_combo.setCurrentIndex(gpu0_index if gpu0_index >= 0 else cpu_index)
        self.device_combo.setEnabled(True)
        self.device_combo.setMinimumHeight(40)
        self.device_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.device_combo.setMinimumContentsLength(20)
        self.device_combo.setStyleSheet(COMBO_STYLE)
        
        # 讓展開的清單夠寬，長型號不會被截斷
        fm = self.device_combo.fontMetrics()
        widest = max(
            fm.horizontalAdvance(self.device_combo.itemText(i))
            for i in range(self.device_combo.count())
        )
        self.device_combo.view().setMinimumWidth(widest + 60)
        
        device_layout.addWidget(device_label)
        device_layout.addWidget(self.device_combo)
        device_layout.addStretch()
        device_frame.setLayout(device_layout)
        
        # ---- 編碼器選擇 (右邊) ----
        encoder_frame = QFrame()
        encoder_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        encoder_layout = QVBoxLayout()
        
        encoder_label = QLabel("編碼器選擇:")
        encoder_label.setStyleSheet("font-weight: bold;")
        
        self.encoder_combo = QComboBox()
        for opt in EncoderType.get_options():
            self.encoder_combo.addItem(opt.label, opt.value)
        self.encoder_combo.setCurrentIndex(3)  # 預設為「跟來源一致」
        self.encoder_combo.setMinimumHeight(40)
        self.encoder_combo.setStyleSheet(COMBO_STYLE)
        
        encoder_layout.addWidget(encoder_label)
        encoder_layout.addWidget(self.encoder_combo)
        encoder_layout.addStretch()
        encoder_frame.setLayout(encoder_layout)
        
        # 左右各佔一半寬度
        device_encoder_layout.addWidget(device_frame, 1)
        device_encoder_layout.addWidget(encoder_frame, 1)
        main_layout.addLayout(device_encoder_layout)
        
        # 輸出路徑區塊
        output_frame = QFrame()
        output_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        output_layout = QHBoxLayout()
        
        output_label = QLabel("輸出位置:")
        self.output_path_input = QLineEdit(str(OUTPUT_DIR / "clips"))
        self.output_path_input.setReadOnly(True)
        browse_output_btn = QPushButton("瀏覽...")
        browse_output_btn.setFixedWidth(80)
        browse_output_btn.clicked.connect(self.browse_output_folder)
        open_output_btn = QPushButton("開啟資料夾")
        open_output_btn.clicked.connect(self.open_output_folder)
        
        output_layout.addWidget(output_label)
        output_layout.addWidget(self.output_path_input)
        output_layout.addWidget(browse_output_btn)
        output_layout.addWidget(open_output_btn)
        output_frame.setLayout(output_layout)
        main_layout.addWidget(output_frame)
        
        # 剪輯按鈕
        self.clip_start_btn = QPushButton("開始輸出")
        self.clip_start_btn.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                font-size: 16px;
                font-weight: bold;
                padding: 10px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
            QPushButton:disabled {
                background-color: #cccccc;
            }
        """)
        self.clip_start_btn.setMinimumHeight(50)
        self.clip_start_btn.clicked.connect(self.start_clip)
        
        # 停止按鈕
        self.clip_stop_btn = QPushButton("停止輸出")
        self.clip_stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #f44336;
                color: white;
                font-size: 14px;
                padding: 8px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #d32f2f;
            }
        """)
        self.clip_stop_btn.setFixedHeight(40)
        self.clip_stop_btn.clicked.connect(self.stop_clip_action)
        
        # 進度條
        self.clip_progress_bar = QProgressBar()
        self.clip_progress_bar.setRange(0, 100)
        self.clip_progress_bar.setValue(0)
        self.clip_progress_bar.setTextVisible(True)
        
        # 狀態標籤
        self.clip_status_label = QLabel("就緒")
        self.clip_status_label.setWordWrap(True)
        self.clip_status_label.setStyleSheet("color: #666;")
        
        # 將所有元素放入主布局
        main_layout.addWidget(self.clip_start_btn)
        main_layout.addWidget(self.clip_stop_btn)
        main_layout.addWidget(self.clip_progress_bar)
        main_layout.addWidget(self.clip_status_label)
        
        widget.setLayout(main_layout)
        
        # 所有剪輯控制項建立後才連接來源變更事件。
        self.clip_start_btn.setEnabled(False)
        self.source_input.textChanged.connect(self.on_source_changed)

        # 小螢幕保留可捲動介面，不讓影片縮圖及時間軸被擠出視窗。
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        return scroll
    
    def create_subtitle_tab(self):
        """建立 Whisper.cpp 字幕輸出分頁。"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(10)
        title = QLabel("📝字幕轉錄")
        title.setStyleSheet("font-size: 18px; font-weight: bold; padding: 10px;")
        layout.addWidget(title)
        desc = QLabel("選擇影片或音訊，使用 Whisper.cpp 自動辨識語音並輸出字幕檔。")
        desc.setStyleSheet("color: #666;")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        source_frame = QFrame()
        source_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        source_layout = QHBoxLayout(source_frame)
        self.subtitle_source_input = QLineEdit()
        self.subtitle_source_input.setPlaceholderText("請輸入或瀏覽影片／音訊檔案路徑...")
        self.subtitle_source_input.setMinimumHeight(40)
        self.subtitle_source_input.setStyleSheet("font-size: 14px; padding: 5px;")
        self.subtitle_browse_btn = QPushButton("瀏覽...")
        self.subtitle_browse_btn.setFixedWidth(80)
        self.subtitle_browse_btn.clicked.connect(self.browse_subtitle_file)
        source_layout.addWidget(QLabel("來源檔案:"))
        source_layout.addWidget(self.subtitle_source_input, 1)
        source_layout.addWidget(self.subtitle_browse_btn)
        layout.addWidget(source_frame)

        def combo_panel(label_text, options):
            frame = QFrame()
            frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
            panel = QVBoxLayout(frame)
            label = QLabel(label_text)
            label.setStyleSheet("font-weight: bold;")
            panel.addWidget(label)
            combo = QComboBox()
            for name, value in options:
                combo.addItem(name, value)
            combo.setMinimumHeight(40)
            combo.setStyleSheet(COMBO_STYLE)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(14)
            combo.setMaxVisibleItems(15)
            panel.addWidget(combo)
            return frame, panel, combo

        language_row = QHBoxLayout()
        lang_frame, lang_panel, self.subtitle_language_combo = combo_panel("辨識語言:", LANGUAGE_OPTIONS)
        self.subtitle_traditional_check = QCheckBox("避免輸出簡體中文（轉換為繁體）")
        self.subtitle_traditional_check.setChecked(True)
        lang_panel.addWidget(self.subtitle_traditional_check)
        format_frame, format_panel, self.subtitle_format_combo = combo_panel("字幕格式:", FORMAT_OPTIONS)
        format_panel.addStretch()
        language_row.addWidget(lang_frame, 1)
        language_row.addWidget(format_frame, 1)
        layout.addLayout(language_row)

        # 字幕設備以 Vulkan 實際看到的 GPU 名稱為準，避免 AMD 內顯等
        # Windows 裝置名稱與 Vulkan 驅動名稱不同而無法正確對應。
        # 若 Vulkan 無法載入，仍可顯示作業系統的設備並於啟動時提示。
        windows_arm = os.name == "nt" and platform.machine().lower() in ("arm64", "aarch64")
        subtitle_processors = [p for p in self.processors if p[0] == "cpu"] if windows_arm else self.processors
        vk_vendor_by_name = {}
        if not windows_arm and (os.name == "nt" or sys.platform.startswith("linux")):
            try:
                vk_devices = list_vulkan_devices()
                if vk_devices:
                    vk_devices = sorted(vk_devices, key=lambda d: 0 if d.kind == "discrete_gpu" else 1)
                    vk_vendor_by_name = {d.name: d.vendor for d in vk_devices}
                    subtitle_processors = [
                        (d.kind, "GPU: " + d.name, None) for d in vk_devices
                    ] + [p for p in self.processors if p[0] == "cpu"]
            except (OSError, RuntimeError):
                pass
        device_options = []
        gpu_number = 0
        for kind, name, uuid in subtitle_processors:
            if kind == "cpu":
                device_options.append((name, ("cpu", "", "", False)))
                continue
            model_name = name.removeprefix("GPU:").strip()
            vendor = vk_vendor_by_name.get(model_name, get_gpu_vendor(model_name))
            backend = "Vulkan" if vendor in ("nvidia", "amd", "intel") else "待確認"
            ambiguous = not uuid and sum(
                1 for other_kind, other_name, other_uuid in subtitle_processors
                if other_kind != "cpu" and other_name == name
            ) > 1
            device_options.append((f"GPU{gpu_number}: {model_name} [{backend}]",
                                   (vendor, model_name, uuid or "", ambiguous)))
            gpu_number += 1
        if not any(info[0] == "cpu" for _, info in device_options):
            device_options.append(("CPU", ("cpu", "", "", False)))

        model_row = QHBoxLayout()
        device_frame, dev_panel, self.subtitle_device_combo = combo_panel("處理設備:", device_options)
        gpu0 = next((i for i, (name, _) in enumerate(device_options) if name.startswith("GPU0:")), 0)
        self.subtitle_device_combo.setCurrentIndex(gpu0)
        fm = self.subtitle_device_combo.fontMetrics()
        self.subtitle_device_combo.view().setMinimumWidth(
            max(fm.horizontalAdvance(name) for name, _ in device_options) + 60
        )
        model_frame, model_panel, self.subtitle_model_combo = combo_panel("Whisper 模型:", MODEL_OPTIONS)
        model_row.addWidget(device_frame, 1)
        model_row.addWidget(model_frame, 1)
        layout.addLayout(model_row)
        self.subtitle_vad_check = QCheckBox("啟用 VAD 語音偵測（減少靜音及背景音樂產生的錯誤字幕）")
        self.subtitle_vad_check.setChecked(True)
        self.subtitle_vad_check.setToolTip("可能略過極輕微或很短的語音；若漏字可取消勾選重試。")
        # 上限為邏輯處理器數量，超過只會互相搶資源；搬到核心較少的電腦時，還原值會自動夾到上限。
        max_threads = default_thread_count()
        self.subtitle_threads_spin = QSpinBox()
        self.subtitle_threads_spin.setRange(1, max_threads)
        self.subtitle_threads_spin.setValue(max_threads)
        self.subtitle_threads_spin.setMinimumHeight(32)
        self.subtitle_threads_spin.setMinimumWidth(80)
        self.subtitle_threads_spin.setToolTip(
            f"預設使用全部 {max_threads} 個執行緒；轉錄時若電腦太卡可調低。"
            "使用 CPU 時影響最大，使用 GPU 時影響較小。"
        )
        threads_label = QLabel(f"CPU 執行緒數（最多 {max_threads}）:")
        threads_label.setToolTip(self.subtitle_threads_spin.toolTip())
        vad_row = QHBoxLayout()
        vad_row.addWidget(self.subtitle_vad_check)
        vad_row.addStretch()
        vad_row.addWidget(threads_label)
        vad_row.addWidget(self.subtitle_threads_spin)
        layout.addLayout(vad_row)

        # 自訂詞彙：提示詞在辨識時參考，取代規則在辨識後修正；兩者可單獨使用。
        vocab_frame = QFrame()
        vocab_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        vocab_row = QHBoxLayout(vocab_frame)

        def vocab_panel(title, placeholder, tooltip):
            panel = QVBoxLayout()
            label = QLabel(title)
            label.setStyleSheet("font-weight: bold;")
            label.setToolTip(tooltip)
            edit = QPlainTextEdit()
            edit.setPlaceholderText(placeholder)
            edit.setToolTip(tooltip)
            edit.setFixedHeight(90)
            edit.setTabChangesFocus(True)
            edit.setStyleSheet("background-color: white; font-size: 13px;")
            panel.addWidget(label)
            panel.addWidget(edit)
            vocab_row.addLayout(panel, 1)
            return edit

        self.subtitle_prompt_edit = vocab_panel(
            "提示詞（每行一個詞，辨識時參考）",
            "例如：\n林霈岑\n曜澄科技",
            "辨識時提示 Whisper 這些詞可能出現，適合人名、品牌與專有名詞。\n"
            "只是提示，不保證每次都正確；和常見詞同音的詞（例如「鏡界」與「境界」）較難改善，請搭配取代規則。\n"
            "辨識語言為中文時，加入提示詞會讓輸出帶有標點符號。",
        )
        self.subtitle_replace_edit = vocab_panel(
            "取代規則（每行一條：錯字 => 正確詞）",
            "例如：\n境界工作室 => 鏡界工作室\n林佩岑 => 林霈岑",
            "辨識完成後把左邊的字直接換成右邊的詞，一定會取代。\n"
            "在繁體轉換之後套用，請用繁體撰寫；英文大小寫需完全相同；只在同一段字幕內取代。\n"
            "右邊留空表示刪除該字；也接受全形的「＝＞」。",
        )
        layout.addWidget(vocab_frame)

        note = QLabel(
            "macOS / Windows ARM64 使用隨程式內附的 Whisper.cpp（CPU）；首次輸出只需下載模型。"
            if sys.platform == "darwin" or windows_arm else
            "依選擇的設備執行，不支援時請手動更換設備。"
            "首次輸出會下載 Lemonade SDK 的 Whisper.cpp 執行檔及模型。"
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 12px;")
        layout.addWidget(note)

        output_frame = QFrame()
        output_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        output_layout = QHBoxLayout(output_frame)
        self.subtitle_output_input = QLineEdit(str(self.subtitle.output_dir))
        self.subtitle_output_input.setReadOnly(True)
        self.subtitle_output_browse_btn = QPushButton("瀏覽...")
        self.subtitle_output_browse_btn.setFixedWidth(80)
        self.subtitle_output_browse_btn.clicked.connect(self.browse_subtitle_output_folder)
        open_btn = QPushButton("開啟資料夾")
        open_btn.clicked.connect(self.open_subtitle_folder)
        output_layout.addWidget(QLabel("輸出位置:"))
        output_layout.addWidget(self.subtitle_output_input, 1)
        output_layout.addWidget(self.subtitle_output_browse_btn)
        output_layout.addWidget(open_btn)
        layout.addWidget(output_frame)

        self.subtitle_start_btn = QPushButton("開始輸出")
        self.subtitle_start_btn.setMinimumHeight(50)
        self.subtitle_start_btn.setStyleSheet(self.clip_start_btn.styleSheet())
        self.subtitle_start_btn.clicked.connect(self.start_subtitle)
        self.subtitle_stop_btn = QPushButton("停止輸出")
        self.subtitle_stop_btn.setFixedHeight(40)
        self.subtitle_stop_btn.setStyleSheet(self.clip_stop_btn.styleSheet() + """
            QPushButton:disabled { background-color: #cccccc; }
        """)
        self.subtitle_stop_btn.clicked.connect(self.stop_subtitle)
        self.subtitle_stop_btn.setEnabled(False)
        self.subtitle_progress_bar = QProgressBar()
        self.subtitle_progress_bar.setRange(0, 100)
        self.subtitle_progress_bar.setValue(0)
        self.subtitle_status_label = QLabel("就緒")
        self.subtitle_status_label.setStyleSheet("color: #666;")
        self.subtitle_status_label.setWordWrap(True)
        for item in (self.subtitle_start_btn, self.subtitle_stop_btn,
                     self.subtitle_progress_bar, self.subtitle_status_label):
            layout.addWidget(item)
        layout.addStretch()
        self.subtitle_language_combo.currentIndexChanged.connect(self.on_subtitle_language_changed)
        self.on_subtitle_language_changed()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def on_subtitle_language_changed(self, *args):
        chinese = self.subtitle_language_combo.currentData() in ("zh", "yue")
        self.subtitle_traditional_check.setEnabled(chinese and self.subtitle_language_combo.isEnabled())
        self.subtitle_traditional_check.setToolTip(
            "辨識語言為中文或粵語時，可將輸出字幕轉為繁體中文。"
            if not chinese else "轉錄完成後使用 OpenCC 轉換為繁體，保留時間碼。"
        )

    def browse_subtitle_file(self):
        current = self.subtitle_source_input.text().strip()
        initial = str(Path(current).parent) if current else str(OUTPUT_DIR / "downloads")
        if not Path(initial).is_dir():
            initial = str(APP_ROOT)
        filename, _ = QFileDialog.getOpenFileName(
            self, "選擇影片或音訊", initial,
            "影片與音訊 (*.mp4 *.mkv *.mov *.avi *.webm *.wmv *.flv *.ts *.m4v "
            "*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.wma);;所有檔案 (*)"
        )
        if filename:
            self.subtitle_source_input.setText(filename)

    def browse_subtitle_output_folder(self):
        """選擇字幕輸出資料夾；正在輸出時不得變更。"""
        if self.subtitle.is_processing():
            return
        current = self.subtitle.output_dir
        initial = current if current.is_dir() else current.parent
        if not initial.is_dir():
            initial = self.subtitle.app_root
        directory = QFileDialog.getExistingDirectory(
            self, "選擇字幕輸出資料夾", str(initial)
        )
        if directory:
            try:
                folder = Path(directory).expanduser().resolve()
                if not folder.is_dir():
                    raise RuntimeError("選擇的資料夾不存在。")
                self.subtitle.output_dir = folder
                self.subtitle_output_input.setText(str(folder))
            except (OSError, RuntimeError) as exc:
                QMessageBox.warning(self, "無法選擇輸出資料夾", str(exc))

    def open_subtitle_folder(self):
        try:
            folder = self.subtitle.output_dir
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                os.startfile(str(folder))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
        except Exception as exc:
            QMessageBox.warning(self, "無法開啟資料夾", str(exc))

    def _set_subtitle_running(self, running):
        self.subtitle_start_btn.setEnabled(not running)
        self.subtitle_stop_btn.setEnabled(running)
        for control in (self.subtitle_source_input, self.subtitle_browse_btn,
                        self.subtitle_language_combo, self.subtitle_format_combo,
                        self.subtitle_device_combo, self.subtitle_model_combo,
                        self.subtitle_vad_check, self.subtitle_threads_spin,
                        self.subtitle_prompt_edit, self.subtitle_replace_edit,
                        self.subtitle_output_browse_btn):
            control.setEnabled(not running)
        self.on_subtitle_language_changed()

    def start_subtitle(self):
        if self.subtitle.is_processing():
            return
        source = self.subtitle_source_input.text().strip().strip('"')
        if not source or not Path(source).is_file():
            QMessageBox.warning(self, "來源檔案", "請選擇有效的影片或音訊檔案。")
            return
        if self.subtitle_device_combo.currentIndex() < 0:
            QMessageBox.warning(self, "未選擇處理設備", "請重新選擇 GPU 或 CPU。")
            return
        replacements, bad_lines = parse_replacements(self.subtitle_replace_edit.toPlainText())
        if bad_lines:
            QMessageBox.warning(
                self, "取代規則格式錯誤",
                "第 " + "、".join(map(str, bad_lines)) + " 行的格式不正確。\n"
                "請改成「錯字 => 正確詞」，例如：境界工作室 => 鏡界工作室",
            )
            return
        vendor, gpu_name, uuid, ambiguous = self.subtitle_device_combo.currentData()
        config = SubtitleConfig(
            source=source,
            language=self.subtitle_language_combo.currentData(),
            model=self.subtitle_model_combo.currentData(),
            output_format=self.subtitle_format_combo.currentData(),
            traditional=(self.subtitle_traditional_check.isChecked()
                         and self.subtitle_traditional_check.isEnabled()),
            vendor=vendor, gpu_name=gpu_name, gpu_uuid=uuid, ambiguous_gpu=ambiguous,
            vad=self.subtitle_vad_check.isChecked(),
            threads=self.subtitle_threads_spin.value(),
            prompt_words=parse_prompt_words(self.subtitle_prompt_edit.toPlainText()),
            replacements=replacements,
        )
        self._set_subtitle_running(True)
        self.subtitle_progress_bar.setValue(0)
        self.subtitle_status_label.setText("正在準備 Whisper.cpp...")
        try:
            if not self.subtitle.start(config, ffmpeg_path=self.installer.get_ffmpeg_path()):
                self._set_subtitle_running(False)
        except Exception as exc:
            self._set_subtitle_running(False)
            self.subtitle_status_label.setText("字幕啟動失敗：" + str(exc))
            QMessageBox.warning(self, "字幕啟動失敗", str(exc))

    def stop_subtitle(self):
        if self.subtitle.is_processing():
            self.subtitle_stop_btn.setEnabled(False)
            self.subtitle_status_label.setText("正在停止字幕轉錄...")
            self.subtitle.stop()

    @pyqtSlot(float, str, str)
    def on_subtitle_progress(self, progress, message, state):
        self.subtitle_progress_bar.setValue(int(progress))
        if state == "處理中" and not self.subtitle_stop_btn.isEnabled():
            return  # 使用者已要求停止，等候背景程序結束。
        self.subtitle_status_label.setText(message)
        if state in ("完成", "失敗", "取消"):
            self._set_subtitle_running(False)
            if self._subtitle_close_pending:
                QTimer.singleShot(0, self.close)
            elif state == "失敗":
                self.subtitle_status_label.setText("字幕轉錄失敗：" + message)
                QMessageBox.warning(self, "字幕轉錄失敗", message)

    def create_separation_tab(self):
        """語音與背景音樂分離：使用固定授權模型，支援 DirectML 或 CPU。"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(10)
        title = QLabel("🎵 語音與背景音樂分離")
        title.setStyleSheet("font-size: 18px; font-weight: bold; padding: 10px;")
        layout.addWidget(title)
        desc = QLabel("選擇影片或音訊，在本機將語音與背景音樂／環境音分離成兩個音訊檔。")
        desc.setStyleSheet("color: #666;")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        source_frame = QFrame()
        source_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        source_layout = QHBoxLayout(source_frame)
        self.separation_source_input = QLineEdit()
        self.separation_source_input.setPlaceholderText("請輸入或瀏覽影片／音訊檔案路徑...")
        self.separation_source_input.setMinimumHeight(40)
        self.separation_source_input.setStyleSheet("font-size: 14px; padding: 5px;")
        self.separation_browse_btn = QPushButton("瀏覽...")
        self.separation_browse_btn.setFixedWidth(80)
        self.separation_browse_btn.clicked.connect(self.browse_separation_file)
        source_layout.addWidget(QLabel("來源檔案:"))
        source_layout.addWidget(self.separation_source_input, 1)
        source_layout.addWidget(self.separation_browse_btn)
        layout.addWidget(source_frame)

        def combo_panel(label_text, options):
            frame = QFrame()
            frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
            panel = QVBoxLayout(frame)
            label = QLabel(label_text)
            label.setStyleSheet("font-weight: bold;")
            panel.addWidget(label)
            combo = QComboBox()
            for label, value in options:
                combo.addItem(label, value)
            combo.setMinimumHeight(40)
            combo.setStyleSheet(COMBO_STYLE)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(14)
            combo.view().setMinimumWidth(max(
                combo.fontMetrics().horizontalAdvance(combo.itemText(i))
                for i in range(combo.count())
            ) + 50)
            panel.addWidget(combo)
            return frame, combo

        # DirectML 的設備索引來自 DXGI，而不是其他分頁的 Vulkan / CUDA 順序。
        adapter_error = ""
        try:
            adapters = [] if (os.name == "nt" and platform.machine().lower() in ("arm64", "aarch64")) else list_directml_adapters()
        except (OSError, RuntimeError) as exc:
            adapters, adapter_error = [], str(exc)
        device_options = [(f"GPU{a.index}: {a.name} [DirectML]", a) for a in adapters]
        cpu_name = next((p[1] for p in self.processors if p[0] == "cpu"), "CPU")
        device_options.append((cpu_name, None))
        row = QHBoxLayout()
        device_frame, self.separation_device_combo = combo_panel("處理設備:", device_options)
        format_frame, self.separation_format_combo = combo_panel("音訊格式:", SEPARATION_FORMAT_OPTIONS)
        row.addWidget(device_frame, 1)
        row.addWidget(format_frame, 1)
        layout.addLayout(row)
        model_row = QHBoxLayout()
        model_frame = QFrame()
        model_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        model_lay = QVBoxLayout(model_frame)
        model_label = QLabel("分離模型:")
        model_label.setStyleSheet("font-weight: bold;")
        model_lay.addWidget(model_label)
        model_name = QLabel(SEPARATION_MODEL_NAME)
        model_name.setWordWrap(True)
        model_lay.addWidget(model_name)
        chunk_frame, self.separation_window_combo = combo_panel("處理分段:", SEPARATION_WINDOW_OPTIONS)
        self.separation_window_combo.setToolTip("8 秒為原模型建議，4 秒可降低顯存需求但可能影響品質。")
        model_row.addWidget(model_frame, 1)
        model_row.addWidget(chunk_frame, 1)
        layout.addLayout(model_row)
        note = QLabel(
            "首次使用會下載固定版本及授權文件（約 129 MB），儲存於 bin/models/voice-isolator/。"
            "語音輸出為單聲道，背景保留雙聲道；預設 MP3（320 kbps）。"
            "適合影片對話及錄音，不保證將歌曲所有演唱聲完全移除。"
            "若指定 GPU 無法執行，請手動選擇其他設備或 CPU。"
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 12px;")
        layout.addWidget(note)
        if not adapters:
            reason = (f"DirectML 顯卡偵測失敗：{adapter_error}" if adapter_error else
                      "Windows ARM64 語音分離目前僅支援 CPU。" if os.name == "nt" and platform.machine().lower() in ("arm64", "aarch64") else
                      "未偵測到可列舉的 DirectML GPU。" if os.name == "nt" else
                      "目前 Linux / macOS 版本使用 CPU；DirectML GPU 加速限 Windows。")
            info = QLabel(reason)
            info.setWordWrap(True)
            info.setStyleSheet("color: #956500;")
            layout.addWidget(info)

        output_frame = QFrame()
        output_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        output_layout = QHBoxLayout(output_frame)
        self.separation_output_input = QLineEdit(str(self.separator.output_dir))
        self.separation_output_input.setReadOnly(True)
        self.separation_output_browse_btn = QPushButton("瀏覽...")
        self.separation_output_browse_btn.setFixedWidth(80)
        self.separation_output_browse_btn.clicked.connect(self.browse_separation_output_folder)
        open_btn = QPushButton("開啟資料夾")
        open_btn.clicked.connect(self.open_separation_folder)
        output_layout.addWidget(QLabel("輸出位置:"))
        output_layout.addWidget(self.separation_output_input, 1)
        output_layout.addWidget(self.separation_output_browse_btn)
        output_layout.addWidget(open_btn)
        layout.addWidget(output_frame)

        self.separation_start_btn = QPushButton("開始分離")
        self.separation_start_btn.setMinimumHeight(50)
        self.separation_start_btn.setStyleSheet(self.clip_start_btn.styleSheet())
        self.separation_start_btn.clicked.connect(self.start_separation)
        self.separation_stop_btn = QPushButton("停止分離")
        self.separation_stop_btn.setFixedHeight(40)
        self.separation_stop_btn.setStyleSheet(self.clip_stop_btn.styleSheet() +
                                               "QPushButton:disabled { background-color: #cccccc; }")
        self.separation_stop_btn.clicked.connect(self.stop_separation)
        self.separation_stop_btn.setEnabled(False)
        self.separation_progress_bar = QProgressBar()
        self.separation_progress_bar.setRange(0, 100)
        self.separation_progress_bar.setValue(0)
        self.separation_status_label = QLabel("就緒")
        self.separation_status_label.setStyleSheet("color: #666;")
        self.separation_status_label.setWordWrap(True)
        for item in (self.separation_start_btn, self.separation_stop_btn,
                     self.separation_progress_bar, self.separation_status_label):
            layout.addWidget(item)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def browse_separation_file(self):
        current = self.separation_source_input.text().strip()
        initial = Path(current).parent if current else OUTPUT_DIR / "downloads"
        if not initial.is_dir():
            initial = self.separator.app_root
        filename, _ = QFileDialog.getOpenFileName(
            self, "選擇影片或音訊", str(initial),
            "影片與音訊 (*.mp4 *.mkv *.mov *.avi *.webm *.wmv *.flv *.ts *.m4v "
            "*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.wma);;所有檔案 (*)"
        )
        if filename:
            self.separation_source_input.setText(filename)

    def browse_separation_output_folder(self):
        if self.separator.is_processing():
            return
        current = self.separator.output_dir
        initial = current if current.is_dir() else current.parent
        if not initial.is_dir():
            initial = self.separator.app_root
        directory = QFileDialog.getExistingDirectory(self, "選擇音訊分離輸出資料夾", str(initial))
        if directory:
            try:
                folder = Path(directory).expanduser().resolve()
                if not folder.is_dir():
                    raise RuntimeError("選擇的資料夾不存在。")
                self.separator.output_dir = folder
                self.separation_output_input.setText(str(folder))
            except (OSError, RuntimeError) as exc:
                QMessageBox.warning(self, "無法選擇輸出資料夾", str(exc))

    def open_separation_folder(self):
        try:
            folder = self.separator.output_dir
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                os.startfile(str(folder))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
        except Exception as exc:
            QMessageBox.warning(self, "無法開啟資料夾", str(exc))

    def _set_separation_running(self, running):
        self.separation_start_btn.setEnabled(not running)
        self.separation_stop_btn.setEnabled(running)
        for control in (self.separation_source_input, self.separation_browse_btn,
                        self.separation_device_combo, self.separation_format_combo,
                        self.separation_window_combo, self.separation_output_browse_btn):
            control.setEnabled(not running)

    def start_separation(self):
        if self.separator.is_processing():
            return
        source = self.separation_source_input.text().strip().strip('"')
        if not source or not Path(source).is_file():
            QMessageBox.warning(self, "來源檔案", "請選擇有效的影片或音訊檔案。")
            return
        if self.separation_device_combo.currentIndex() < 0:
            QMessageBox.warning(self, "未選擇處理設備", "請重新選擇 GPU 或 CPU。")
            return
        config = SeparationConfig(
            source=source,
            output_format=self.separation_format_combo.currentData(),
            window_seconds=self.separation_window_combo.currentData(),
            adapter=self.separation_device_combo.currentData(),
        )
        self._set_separation_running(True)
        self.separation_progress_bar.setValue(0)
        self.separation_status_label.setText("正在準備語音分離模型...")
        try:
            if not self.separator.start(config, ffmpeg_path=self.installer.get_ffmpeg_path()):
                self._set_separation_running(False)
        except Exception as exc:
            self._set_separation_running(False)
            self.separation_status_label.setText("語音分離啟動失敗：" + str(exc))
            QMessageBox.warning(self, "語音分離啟動失敗", str(exc))

    def stop_separation(self):
        if self.separator.is_processing():
            self.separation_stop_btn.setEnabled(False)
            self.separation_status_label.setText("正在停止語音分離...")
            self.separator.stop()

    @pyqtSlot(float, str, str)
    def on_separation_progress(self, progress, message, state):
        self.separation_progress_bar.setValue(int(progress))
        if state == "處理中" and not self.separation_stop_btn.isEnabled():
            return
        self.separation_status_label.setText(message)
        if state in ("完成", "失敗", "取消"):
            self._set_separation_running(False)
            if self._subtitle_close_pending:
                QTimer.singleShot(0, self.close)
            elif state == "失敗":
                self.separation_status_label.setText("語音分離失敗：" + message)
                QMessageBox.warning(self, "語音分離失敗", message)

    def closeEvent(self, event):
        # 字幕與語音分離都停止後才關閉程式，避免留下運算或未完成的檔案。
        if self.subtitle.is_processing() or self.separator.is_processing():
            event.ignore()
            if not self._subtitle_close_pending:
                self._subtitle_close_pending = True
                if self.subtitle.is_processing():
                    self.stop_subtitle()
                    self.subtitle_status_label.setText("正在停止字幕轉錄，完成後將關閉視窗...")
                if self.separator.is_processing():
                    self.stop_separation()
                    self.separation_status_label.setText("正在停止語音分離，完成後將關閉視窗...")
            return
        self._save_preferences()
        super().closeEvent(event)

    # 記憶的是使用者選項，不是影片網址、來源檔案或某段影片的時間軸。
    _PREF_COMBOS = (
        "quality_combo", "audio_format_combo", "encoder_combo",
        "subtitle_language_combo", "subtitle_format_combo", "subtitle_model_combo",
        "separation_format_combo", "separation_window_combo",
    )
    _PREF_DEVICES = (
        ("device_combo", "剪輯"),
        ("subtitle_device_combo", "字幕"),
        ("separation_device_combo", "語音分離"),
    )
    _PREF_CHECKS = (
        "cb_writethumbnail", "cb_avoid_vp09", "cb_retries", "cb_merge_format", "cb_audio_only",
        "subtitle_traditional_check", "subtitle_vad_check",
    )
    _PREF_SPINS = ("subtitle_threads_spin",)
    _PREF_TEXTS = ("subtitle_prompt_edit", "subtitle_replace_edit")
    # 四個預設路徑都以程式所在位置為基準，與自訂絕對路徑分開保存。
    _DEFAULT_OUTPUT_SUBDIRS = {
        "location_input": "downloads",
        "output_path_input": "clips",
        "subtitle_output_input": "subtitle",
        "separation_output_input": "separation",
    }
    _PREF_PATHS = tuple(_DEFAULT_OUTPUT_SUBDIRS)
    _OUTPUT_PATHS_VERSION = 2

    @staticmethod
    def _output_path_key(path):
        """只做字串正規化；不要在啟動時存取外接磁碟或網路資料夾。"""
        return os.path.normcase(os.path.normpath(str(path)))

    def _default_output_path(self, name):
        return OUTPUT_DIR / self._DEFAULT_OUTPUT_SUBDIRS[name]

    def _relative_default_output_path(self, name):
        # 使用固定的 POSIX 形式，避免不同平台的分隔符造成設定不相容。
        return "output/" + self._DEFAULT_OUTPUT_SUBDIRS[name]

    def _legacy_default_output_fields(self, prefs):
        """舊版未區分預設／自訂；辨識已知的舊專案標準輸出結構。

        同一舊根目錄下多個標準輸出資料夾，或符合既有程式名稱的根目錄，
        視為舊預設。只出現一個不明根目錄的標準形式，則保留為自訂。
        此遷移只作用於舊版未標記格式的設定，不會重新判斷新版自訂路徑。
        """
        if prefs.get("_output_paths_version") == self._OUTPUT_PATHS_VERSION:
            return set()
        recognized_roots = {"剪輯工具箱", "videotoolbox", "cliptoolbox", "clip-toolbox"}
        groups = {}
        defaults = set()
        for name, folder in self._DEFAULT_OUTPUT_SUBDIRS.items():
            value = prefs.get(name)
            if not isinstance(value, str) or not value or not Path(value).is_absolute():
                continue
            key = self._output_path_key(value)
            if key == self._output_path_key(self._default_output_path(name)):
                defaults.add(name)
                continue
            # 只接受原本的 output/<對應分頁> 路徑結構，而不是任意相似的名稱。
            path = Path(os.path.normpath(value))
            if (os.path.normcase(path.name) != os.path.normcase(folder)
                    or os.path.normcase(path.parent.name) != os.path.normcase("output")):
                continue
            root = path.parent.parent
            groups.setdefault(self._output_path_key(root), []).append(name)
            if root.name.casefold() in recognized_roots:
                defaults.add(name)
        for fields in groups.values():
            if len(fields) >= 2:
                defaults.update(fields)
        return defaults

    def _device_identity(self, widget_name, index=None):
        """不儲存 GPU 選單索引；依實際卡片識別資訊還原。"""
        combo = getattr(self, widget_name)
        index = combo.currentIndex() if index is None else index
        if index < 0:
            return None
        data = combo.itemData(index)
        if widget_name == "device_combo":
            if data == "cpu":
                return {"kind": "cpu"}
            if data not in ("discrete_gpu", "integrated_gpu"):
                return None
            return {
                "kind": "gpu",
                "name": re.sub(r"^GPU\d+:\s*", "", combo.itemText(index)).strip(),
                "uuid": str(combo.itemData(index, Qt.UserRole + 1) or ""),
            }
        if widget_name == "subtitle_device_combo":
            if not isinstance(data, (tuple, list)) or len(data) != 4:
                return None
            vendor, name, gpu_uuid, ambiguous = data
            if vendor == "cpu":
                return {"kind": "cpu"}
            return {"kind": "gpu", "name": name, "vendor": vendor,
                    "uuid": str(gpu_uuid or ""), "ambiguous": bool(ambiguous)}
        if data is None:  # 語音分離的 CPU 選項，其 UserRole 本來就是 None。
            return {"kind": "cpu"}
        return {"kind": "gpu", "name": data.name, "vendor": data.vendor_id, "luid": data.luid}

    def _restore_device(self, name, saved):
        combo = getattr(self, name)
        if not isinstance(saved, dict) or saved.get("kind") not in ("cpu", "gpu"):
            return True
        candidates = []
        exact = []
        def normalized(value):
            return str(value or "").strip().casefold()
        for i in range(combo.count()):
            key = self._device_identity(name, i)
            if not key or key.get("kind") != saved["kind"]:
                continue
            if saved["kind"] == "cpu":
                candidates.append(i)
                continue
            # UUID 存在時只接受同一個 UUID，不因 GPU0/GPU1 位置變更而改選其他卡。
            if saved.get("uuid"):
                if normalized(key.get("uuid")) == normalized(saved["uuid"]):
                    exact.append(i)
                continue
            if (normalized(key.get("name")) != normalized(saved.get("name"))
                    or key.get("vendor") != saved.get("vendor")
                    or key.get("ambiguous")):
                continue
            candidates.append(i)
            # DXGI LUID 可能在重新開機後變更；相同名稱／廠牌且唯一時才允許還原。
            if saved.get("luid") and key.get("luid") == saved.get("luid"):
                exact.append(i)
        matches = exact or candidates
        if len(matches) == 1:
            combo.setCurrentIndex(matches[0])
            return True
        combo.setPlaceholderText("原處理設備無法確認，請重新選擇")
        combo.setCurrentIndex(-1)
        return False

    def _read_preferences(self):
        try:
            raw = self._settings.value("preferences", "{}", type=str)
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (TypeError, ValueError):
            return {}

    def _initialize_preferences(self):
        """所有分頁元件建立後再還原，防止未建立的元件被存取。"""
        self._saved_preferences = self._read_preferences() if self.remember_settings_check.isChecked() else {}
        prefs = self._saved_preferences
        missing = []
        for name in self._PREF_COMBOS:
            if name in prefs:
                combo = getattr(self, name)
                index = combo.findData(prefs[name])
                if index >= 0:
                    combo.setCurrentIndex(index)
        for name, tab in self._PREF_DEVICES:
            if name in prefs and not self._restore_device(name, prefs[name]):
                missing.append(tab)
        for name in self._PREF_CHECKS:
            if isinstance(prefs.get(name), bool):
                getattr(self, name).setChecked(prefs[name])
        for name in self._PREF_SPINS:
            value = prefs.get(name)
            # bool 是 int 的子類別，需排除；超出範圍由 QSpinBox 自動夾到上下限。
            if isinstance(value, int) and not isinstance(value, bool):
                getattr(self, name).setValue(value)
        for name in self._PREF_TEXTS:
            if isinstance(prefs.get(name), str):
                getattr(self, name).setPlainText(prefs[name])
        legacy_defaults = self._legacy_default_output_fields(prefs)
        for name in self._PREF_PATHS:
            value = prefs.get(name)
            default_path = self._default_output_path(name)
            # 預設是相對於程式位置的固定標記，介面仍顯示完整的實際路徑。
            # 不接受任意相對路徑，避免把輸出位置錯設為目前工作目錄。
            if name in legacy_defaults or value == self._relative_default_output_path(name):
                getattr(self, name).setText(str(default_path))
            elif isinstance(value, str) and value and Path(value).is_absolute():
                # 不在開啟程式時嘗試建立使用者先前選擇的外接磁碟資料夾。
                getattr(self, name).setText(value)
            else:
                getattr(self, name).setText(str(default_path))
        self.downloader.download_dir = Path(self.location_input.text())
        self.downloader.output_dir = self.downloader.download_dir
        self.subtitle.output_dir = Path(self.subtitle_output_input.text())
        self.separator.output_dir = Path(self.separation_output_input.text())
        self.update_downloader_config()
        self.on_subtitle_language_changed()

        # 還原完成才註冊變更訊號，避免啟動時覆寫已存的設定。
        for name in self._PREF_COMBOS + tuple(n for n, _ in self._PREF_DEVICES):
            getattr(self, name).currentIndexChanged.connect(self._schedule_preferences_save)
        for name in self._PREF_CHECKS:
            getattr(self, name).toggled.connect(self._schedule_preferences_save)
        for name in self._PREF_SPINS:
            getattr(self, name).valueChanged.connect(self._schedule_preferences_save)
        for name in self._PREF_TEXTS:
            getattr(self, name).textChanged.connect(self._schedule_preferences_save)
        for name in self._PREF_PATHS:
            getattr(self, name).textChanged.connect(self._schedule_preferences_save)
        self.remember_settings_check.toggled.connect(self._on_remember_settings_changed)
        if missing:
            self.statusBar().showMessage("、".join(missing) + "：原處理設備已不存在或無法確認，請重新選擇。")
            self.settings_save_status.setText("已還原設定；部分原處理設備無法確認，請重新選擇。")
        elif prefs:
            self.settings_save_status.setText("已還原上次設定。")
        elif self.remember_settings_check.isChecked():
            self.settings_save_status.setText("已啟用自動記憶設定。")
        else:
            self.settings_save_status.setText("已停用記憶設定；下次開啟使用預設值。")

    def _schedule_preferences_save(self, *args):
        if self.remember_settings_check.isChecked():
            self._settings_timer.start()

    def _on_remember_settings_changed(self, checked):
        self._settings_timer.stop()
        self._settings.setValue("remember_settings", checked)
        if checked:
            self._save_preferences()
        else:
            self._settings.remove("preferences")
            self._saved_preferences = {}
            self._settings.sync()
            self.settings_save_status.setText(
                "已停用記憶設定；下次開啟使用預設值。"
                if self._settings.status() == QSettings.NoError else "無法寫入設定檔。"
            )

    def _save_preferences(self):
        """短時間內多次選擇合併寫入，關閉視窗時再同步一次。"""
        self._settings_timer.stop()
        if not self.remember_settings_check.isChecked():
            return
        data = dict(self._saved_preferences)
        for name in self._PREF_COMBOS:
            combo = getattr(self, name)
            if combo.currentIndex() >= 0:
                data[name] = combo.currentData()
        for name, _ in self._PREF_DEVICES:
            identity = self._device_identity(name)
            if identity is not None:
                data[name] = identity
            # 若之前的 GPU 暫時不存在，保留記憶，不將空選項覆蓋原有設備。
        for name in self._PREF_CHECKS:
            data[name] = getattr(self, name).isChecked()
        for name in self._PREF_SPINS:
            data[name] = getattr(self, name).value()
        for name in self._PREF_TEXTS:
            data[name] = getattr(self, name).toPlainText()
        for name in self._PREF_PATHS:
            value = getattr(self, name).text()
            if (not value or not Path(value).is_absolute()
                    or self._output_path_key(value) == self._output_path_key(self._default_output_path(name))):
                data[name] = self._relative_default_output_path(name)
            else:
                data[name] = value
        # 記錄格式版本，之後絕不把使用者保存的自訂絕對路徑猜成舊預設。
        data["_output_paths_version"] = self._OUTPUT_PATHS_VERSION
        self._settings.setValue("remember_settings", True)
        self._settings.setValue("preferences", json.dumps(data, ensure_ascii=False))
        self._settings.sync()
        if self._settings.status() == QSettings.NoError:
            self._saved_preferences = data
            self.settings_save_status.setText("設定已自動儲存。")
        else:
            self.settings_save_status.setText("儲存設定失敗，請檢查設定檔的寫入權限。")

    def create_settings_tab(self):
        """建立元件版本及記憶設定頁面。"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(10)
        title = QLabel("⚙️ 設定")
        title.setStyleSheet("font-size: 18px; font-weight: bold; padding: 10px;")
        layout.addWidget(title)

        memory_frame = QFrame()
        memory_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        memory = QVBoxLayout(memory_frame)
        memory_title = QLabel("記憶設定")
        memory_title.setStyleSheet("font-weight: bold;")
        memory.addWidget(memory_title)
        self.remember_settings_check = QCheckBox("記憶上次設定（自動儲存）")
        try:
            remembered = self._settings.value("remember_settings", True, type=bool)
        except (TypeError, ValueError):
            remembered = True
        self.remember_settings_check.setChecked(remembered)
        memory.addWidget(self.remember_settings_check)
        description = QLabel("記憶各分頁的畫質、設備、編碼器、語言、模型、格式、執行緒數、自訂詞彙、勾選選項與輸出資料夾。"
                             "預設輸出位置跟隨程式所在資料夾；自訂位置保留絕對路徑。"
                             "不保存影片網址、來源檔案、剪輯時間軸。")
        description.setStyleSheet("color: #666;")
        description.setWordWrap(True)
        memory.addWidget(description)
        config_path = QLabel("設定檔：" + self._settings.fileName())
        config_path.setTextFormat(Qt.PlainText)
        config_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        config_path.setWordWrap(True)
        config_path.setStyleSheet("color: #666; font-size: 12px;")
        memory.addWidget(config_path)
        self.settings_save_status = QLabel("就緒")
        self.settings_save_status.setStyleSheet("color: #666;")
        self.settings_save_status.setWordWrap(True)
        memory.addWidget(self.settings_save_status)
        layout.addWidget(memory_frame)

        versions_frame = QFrame()
        versions_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        versions = QVBoxLayout(versions_frame)
        head = QHBoxLayout()
        heading = QLabel("元件版本")
        heading.setStyleSheet("font-weight: bold;")
        head.addWidget(heading)
        head.addStretch()
        self.refresh_versions_btn = QPushButton("重新整理")
        self.refresh_versions_btn.setFixedWidth(100)
        self.refresh_versions_btn.clicked.connect(self.refresh_component_versions)
        head.addWidget(self.refresh_versions_btn)
        versions.addLayout(head)
        self.version_status_label = QLabel("開啟本分頁時會查詢本機版本，不會下載或更新任何工具。")
        self.version_status_label.setWordWrap(True)
        self.version_status_label.setStyleSheet("color: #666;")
        versions.addWidget(self.version_status_label)
        self.version_form = QFormLayout()
        self.version_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.version_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.version_form.setVerticalSpacing(9)
        self.version_form.setHorizontalSpacing(20)
        versions.addLayout(self.version_form)
        layout.addWidget(versions_frame)
        layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def _on_tab_changed(self, index):
        if self.centralWidget().widget(index) is self.settings_tab_widget:
            self.refresh_component_versions()

    def refresh_component_versions(self):
        if self._version_query_running:
            return
        self._version_query_running = True
        self.refresh_versions_btn.setEnabled(False)
        self.version_status_label.setText("正在查詢本機元件版本…")
        paths = VersionPaths(
            yt_dlp=Path(self.installer.get_yt_dlp_path()),
            ffmpeg=Path(self.installer.get_ffmpeg_path()),
            whisper_root=self.subtitle.app_root,
            whisper_runtime=self.subtitle.runtime_dir,
            whisper_models=self.subtitle.model_dir,
            separation_model=self.separator.model_dir,
            separation_name=SEPARATION_MODEL_NAME,
            separation_revision=SEPARATION_MODEL_REVISION,
            pyqt_version=PYQT_VERSION_STR,
            qt_version=qVersion(),
        )
        def worker():
            try:
                rows = collect_component_versions(paths)
            except Exception as exc:
                rows = [("查詢失敗", str(exc))]
            try:
                self.settings_versions_signal.emit(rows)
            except RuntimeError:
                pass  # 視窗可能已關閉。
        try:
            threading.Thread(target=worker, name="component-versions", daemon=True).start()
        except RuntimeError as exc:
            self._on_component_versions([("查詢失敗", str(exc))])

    @pyqtSlot(object)
    def _on_component_versions(self, rows):
        self._version_query_running = False
        self.refresh_versions_btn.setEnabled(True)
        while self.version_form.rowCount():
            self.version_form.removeRow(0)
        for name, version in rows:
            label = QLabel(name)
            label.setStyleSheet("font-weight: bold;")
            value = QLabel(str(version))
            value.setTextFormat(Qt.PlainText)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value.setWordWrap(True)
            self.version_form.addRow(label, value)
        self.version_status_label.setText(
            "版本僅反映本機狀態；未下載的項目可於首次使用時安裝。"
            if rows and rows[0][0] != "查詢失敗" else "版本查詢失敗，可按重新整理重試。"
        )

    def stop_clip_action(self):
        """停止剪輯"""
        if self.editor.is_processing():
            self.editor.stop_clip()
            self.clip_status_label.setText("正在停止...")
    


def load_application_icon():
    """從可用資源載入圖示，直接確認能解碼，而不只檢查 QIcon.isNull()。"""
    import base64

    filenames = ("tool.ico", "tool.png") if sys.platform == "win32" else ("tool.png", "tool.ico")
    for root in dict.fromkeys((RESOURCE_ROOT, APP_ROOT)):
        for name in filenames:
            path = root / "assets" / name
            if not path.is_file():
                continue
            icon = QIcon(str(path))
            if not icon.pixmap(32, 32).isNull():
                return icon

    pixmap = QPixmap()
    if pixmap.loadFromData(base64.b64decode(_EMBEDDED_ICON_PNG), "PNG") and not pixmap.isNull():
        return QIcon(pixmap)
    if sys.stderr is not None:
        print("[程式圖示] 無法載入圖示資源及內建圖示。", file=sys.stderr)
    return QIcon()


def _write_windows_icon(icon, path):
    """從已成功載入的 Qt 圖示產生原生 ICO，不需要額外的 Pillow 依賴。"""
    import struct
    from PyQt5.QtCore import QBuffer, QIODevice

    frames = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = icon.pixmap(size, size)
        if pixmap.isNull():
            continue
        buffer = QBuffer()
        if not buffer.open(QIODevice.WriteOnly):
            continue
        if pixmap.save(buffer, "PNG"):
            frames.append((pixmap.width(), pixmap.height(), bytes(buffer.data())))
        buffer.close()

    if not frames:
        raise OSError("無法產生 Windows ICO")
    offset = 6 + 16 * len(frames)
    entries = []
    for width, height, payload in frames:
        entries.append(struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32,
                                   len(payload), offset))
        offset += len(payload)
    path.write_bytes(struct.pack("<HHH", 0, 1, len(frames)) +
                     b"".join(entries) + b"".join(payload for _, _, payload in frames))


def _set_native_windows_icon(window, icon):
    """額外設定 Win32 大、小視窗圖示；返回本程式擁有的 HICON，供結束時釋放。"""
    if sys.platform != "win32" or icon.pixmap(32, 32).isNull():
        return None

    import ctypes
    from ctypes import wintypes
    import tempfile

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    load_image = user32.LoadImageW
    load_image.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT]
    load_image.restype = wintypes.HANDLE
    send_message = user32.SendMessageW
    send_message.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    send_message.restype = ctypes.c_ssize_t
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL

    hwnd = int(window.winId())
    handles = []
    try:
        with tempfile.TemporaryDirectory(prefix="videotoolbox-icon-") as temp:
            ico_path = Path(temp) / "tool.ico"
            _write_windows_icon(icon, ico_path)
            # ICON_BIG=1, ICON_SMALL=0；IMAGE_ICON=1, LR_LOADFROMFILE=0x10。
            for kind, cx, cy in ((1, 11, 12), (0, 49, 50)):
                handle = load_image(None, str(ico_path), 1,
                                    user32.GetSystemMetrics(cx),
                                    user32.GetSystemMetrics(cy), 0x0010)
                if not handle:
                    continue
                handles.append((kind, handle))
                send_message(hwnd, 0x0080, kind, handle)  # WM_SETICON
        if not handles and sys.stderr is not None:
            print("[工作列圖示] Windows 原生圖示載入失敗，保留 Qt 圖示。", file=sys.stderr)
    except Exception as exc:
        if sys.stderr is not None:
            print(f"[工作列圖示] 原生圖示設定失敗：{exc}", file=sys.stderr)
    return user32, hwnd, handles


def _release_native_windows_icon(state):
    if state is None:
        return
    user32, hwnd, handles = state
    for kind, handle in handles:
        # 僅移除及釋放自己建立的 HICON，不釋放 Qt 或系統擁有的圖示。
        if user32.IsWindow(hwnd) and user32.SendMessageW(hwnd, 0x007F, kind, 0) == handle:
            user32.SendMessageW(hwnd, 0x0080, kind, 0)
        user32.DestroyIcon(handle)


def main():
    """主程式入口"""
    # 使用 Qt 自動選擇的原生桌面平台插件（Windows：windows）。
    # 設定固定 AppUserModelID，讓 Windows 工作列識別本程式，而非 Python。
    # 必須在建立 QApplication 或顯示任何視窗之前執行。
    if sys.platform == "win32":
        try:
            import ctypes

            set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            set_app_id.argtypes = [ctypes.c_wchar_p]
            set_app_id.restype = ctypes.c_long
            result = set_app_id("VideoToolbox.Desktop")
            if result < 0 and sys.stderr is not None:
                print(f"[工作列圖示] 設定 AppUserModelID 失敗：0x{result & 0xFFFFFFFF:08X}", file=sys.stderr)
        except (OSError, AttributeError) as exc:
            # 即使 Shell API 無法使用，也不要因此阻止程式啟動。
            if sys.stderr is not None:
                print(f"[工作列圖示] 設定 AppUserModelID 失敗：{exc}", file=sys.stderr)

    # CI/發布前檢查：可用同一入口測原始碼及實際打包執行檔。
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        from src.services.self_test import run
        sys.exit(run(sys.modules[__name__], sys.argv[2:]))

    app = QApplication(sys.argv)
    icon = load_application_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = MainWindow()
    if not icon.isNull():
        window.setWindowIcon(icon)
    window.show()

    native_icon_state = None
    if sys.platform == "win32":
        try:
            native_icon_state = _set_native_windows_icon(window, icon)
        except Exception as exc:
            if sys.stderr is not None:
                print(f"[工作列圖示] 原生圖示設定失敗：{exc}", file=sys.stderr)
    try:
        exit_code = app.exec_()
    finally:
        _release_native_windows_icon(native_icon_state)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()