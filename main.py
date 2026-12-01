#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
剪輯工具箱 主程式
Video Downloader & Editor
"""

import sys
import os
import re
import platform
import subprocess
from pathlib import Path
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
APP_ROOT = Path(__file__).parent.resolve()
BIN_DIR = APP_ROOT / "bin"
OUTPUT_DIR = APP_ROOT / "output"

# 加入專案根目錄到 Python 路徑
sys.path.insert(0, str(APP_ROOT))

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout,
    QLabel, QProgressDialog, QLineEdit, QPushButton, QComboBox,
    QCheckBox, QHBoxLayout, QFrame, QFileDialog, QProgressBar,
    QSizePolicy, QScrollArea, QGraphicsView, QGraphicsScene,
    QSlider, QSpinBox, QDoubleSpinBox, QGroupBox, QFormLayout
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, pyqtSlot, QSize, QEvent, QRegExp
from PyQt5.QtGui import QIcon, QPixmap, QImage, QRegExpValidator

from src.services.installer import ToolInstaller
from src.services.downloader import VideoDownloader, QualityOption, QUALITY_OPTIONS
from src.services.editor import VideoEditor, EncoderType, ProcessingDevice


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
    回傳 [(kind, 顯示名稱), ...]，順序：獨顯 → 內顯 → CPU。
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

    # 備援：用 nvidia-smi 取得 NVIDIA 顯卡型號
    if not gpu_names:
        out = _run_command(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
        gpu_names = [line.strip() for line in out.splitlines() if line.strip()]

    if not cpu_name:
        cpu_name = platform.processor().strip() or "未知 CPU"

    # 過濾虛擬顯示卡
    gpu_names = [
        g for g in gpu_names
        if not any(k in g.lower() for k in _VIRTUAL_GPU_KEYWORDS)
    ]

    gpus = [(_classify_gpu(name), name) for name in gpu_names]
    gpus.sort(key=lambda item: 0 if item[0] == "discrete_gpu" else 1)

    processors = [(kind, f"GPU: {name}") for kind, name in gpus]
    processors.append(("cpu", f"CPU: {cpu_name}"))
    return processors


class ThumbnailUpdateEvent(QEvent):
    """縮圖更新事件"""
    # 定義自訂事件類型
    EventType = QEvent.registerEventType()
    
    def __init__(self, thumbnail_data: bytes, time_offset: float):
        super().__init__(ThumbnailUpdateEvent.EventType)
        self.thumbnail_data = thumbnail_data
        self.time_offset = time_offset


class ThumbnailView(QGraphicsView):
    """處理縮圖更新事件的 QGraphicsView"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._main_window = None
    
    def set_main_window(self, main_window):
        """設定主視窗引用，用於事件轉發"""
        self._main_window = main_window
    
    def event(self, event):
        """處理事件"""
        if isinstance(event, ThumbnailUpdateEvent) and self._main_window:
            # 轉發事件給主視窗處理
            self._main_window.handle_thumbnail_update(event)
            return True
        return super().event(event)


class MainWindow(QMainWindow):
    """主視窗"""

    # 工作執行緒只發送訊號，不直接操作 Qt 介面。
    download_progress_signal = pyqtSignal(float, str, str)
    clip_progress_signal = pyqtSignal(float, str, str)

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
        
        # 建立 UI
        self.setup_ui()
        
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
            if hasattr(self, 'speed_label'):
                self.speed_label.setText(f"下載速度: {speed}")

            if speed in ("完成", "失敗", "取消"):
                self.download_btn.setEnabled(True)
                print(f"[下載] {message}", flush=True)

        # 由 Qt 主事件迴圈正常處理畫面更新，不手動呼叫 processEvents()。
    
    def initialize_tools(self):
        """初始化並確保工具已安裝"""
        # 檢查 yt-dlp
        is_installed = self.installer.check_yt_dlp(check_version=False)
        if not is_installed:
            self.show_download_dialog("正在安裝 yt-dlp...", self.installer.download_yt_dlp)
        else:
            # 檢查是否為最新版本
            current_version = self.installer.get_yt_dlp_version()
            latest_version = self.installer.get_latest_yt_dlp_version()
            
            if current_version and latest_version:
                if current_version != latest_version:
                    print(f"yt-dlp 版本過時: 目前 {current_version}，最新 {latest_version}")
                else:
                    print(f"yt-dlp 已安裝 (最新版本 {current_version})")
            else:
                print("yt-dlp 已安裝")
        
        # 檢查 FFmpeg
        if not self.installer.check_ffmpeg():
            self.show_download_dialog("正在安裝 FFmpeg...", self.installer.download_ffmpeg)
        else:
            print("FFmpeg 已安裝")
        
        # 初始化完成後更新首頁工具狀態顯示
        self.refresh_home_status()
    
    @pyqtSlot(float, str, str)
    def on_clip_progress(self, progress: float, message: str, detail: str):
        """剪輯進度回調函數"""
        if hasattr(self, 'clip_progress_bar') and self.clip_progress_bar:
            self.clip_progress_bar.setValue(int(progress))
        if hasattr(self, 'clip_status_label') and self.clip_status_label:
            self.clip_status_label.setText(f"{message} {detail}" if detail else message)
        
        if message in ("完成", "失敗", "取消"):
            if hasattr(self, 'clip_start_btn'):
                self.clip_start_btn.setEnabled(True)
    
    def show_download_dialog(self, title: str, download_func):
        """顯示下載進度對話框"""
        dialog = QProgressDialog(title, "取消", 0, 100, self)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumWidth(350)
        
        self._progress_dialog = dialog
        
        # 執行下載 (進度回調已在 __init__ 中設定)
        if download_func.__name__ == "download_yt_dlp":
            result = self.installer.download_yt_dlp()
            # 下載完成後更新 yt_dlp_path
            if result:
                self.downloader.yt_dlp_path = self.installer.get_yt_dlp_path()
                print(f"yt-dlp 路徑已更新: {self.downloader.yt_dlp_path}")
        else:
            result = self.installer.download_ffmpeg()
        
        dialog.close()
        
        if result:
            print("✓ 下載完成")
        else:
            print("✗ 下載失敗")
    
    def setup_ui(self):
        """建立使用者介面"""
        tab_widget = QTabWidget()
        
        # 加入分頁
        self.home_tab_widget = self.create_home_tab()
        tab_widget.addTab(self.home_tab_widget, "🏠 首頁")
        tab_widget.addTab(self.create_download_tab(), "📥 下載影片")
        tab_widget.addTab(self.create_edit_tab(), "✂️ 剪輯影片")
        tab_widget.addTab(self.create_settings_tab(), "⚙️ 設定")
        
        self.setCentralWidget(tab_widget)
    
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
        
        # 下載按鈕
        self.download_btn = QPushButton("▶ 下載影片")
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
        
        # 下載速度顯示
        self.speed_label = QLabel("下載速度: 尚未開始")
        self.speed_label.setStyleSheet("color: #666;")
        
        # 進度條
        self.download_progress_bar = QProgressBar()
        self.download_progress_bar.setRange(0, 100)
        self.download_progress_bar.setValue(0)
        self.download_progress_bar.setTextVisible(True)
        
        self.download_progress_label = QLabel("")
        self.download_progress_label.setStyleSheet("color: #666;")
        
        # 停止按鈕
        self.stop_btn = QPushButton("⏹ 停止下載")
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
        main_layout.addWidget(self.speed_label)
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
    
    def time_str_to_seconds(self, time_str: str) -> float:
        """將 hh:mm:ss 格式時間轉為秒數"""
        try:
            parts = time_str.strip().split(":")
            if len(parts) == 3:
                hours, minutes, seconds = map(float, parts)
                return hours * 3600 + minutes * 60 + seconds
            return 0.0
        except (ValueError, AttributeError):
            return 0.0
    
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
            print("請先輸入影片 URL")
            return
        
        # 檢查 URL 是否有效
        if not url.startswith(("http://", "https://")):
            print("請輸入有效的 URL")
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
    
    def update_downloader_config(self):
        """更新下載器配置"""
        # 取得選中的畫質
        quality_index = self.quality_combo.currentIndex()
        self.downloader.selected_quality = self.quality_combo.itemData(quality_index)
        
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
    
    def on_source_changed(self, _text: str):
        """來源路徑變更：路徑是有效檔案才啟用「開始剪輯」"""
        source_path = self.get_source_path()
        is_valid = bool(source_path and source_path.is_file())
        
        # 剪輯進行中不要被輸入框改動重新啟用按鈕
        if not self.editor.is_processing():
            self.clip_start_btn.setEnabled(is_valid)
    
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
    
    def toggle_device_selection(self):
        """切換設備選擇模式"""
        is_gpu_enabled = self.cb_cpu_gpu.isChecked()
        self.device_combo.setEnabled(is_gpu_enabled)
        
        if is_gpu_enabled:
            # 回到清單第一項 (優先是獨顯)
            self.device_combo.setCurrentIndex(0)
        else:
            # 不使用 GPU，切換到 CPU 那一項
            cpu_index = self.device_combo.findData("cpu")
            if cpu_index >= 0:
                self.device_combo.setCurrentIndex(cpu_index)
            self.editor.set_device("cpu")
    
    def on_device_selected(self):
        """設備選擇變更"""
        selected_device = self.device_combo.currentData()
        self.editor.set_device(selected_device)
        
        # 如果選擇的是 NVIDIA 獨顯，檢查 CUDA 可用性
        if (
            selected_device == "discrete_gpu"
            and "nvidia" in self.device_combo.currentText().lower()
            and not self._has_cuda()
        ):
            print("⚠ 注意：未偵測到 NVIDIA 驅動 (nvidia-smi)，獨顯編碼可能不可用")
    
    def update_thumbnail_now(self):
        """立即更新縮圖"""
        source_path = self.get_source_path()
        if not source_path or not source_path.is_file():
            return
        
        time_offset = self.time_str_to_seconds(self.start_time_input.text())
        
        # 取得縮圖
        self._update_thumbnail_async(source_path, time_offset)
    
    def update_thumbnail_preview(self, value: int):
        """縮圖滑桿預覽更新"""
        # 這裡可以根據滑桿值動態更新縮圖
        pass
    
    def _update_thumbnail_async(self, video_path: Path, time_offset: float):
        """非同步取得縮圖"""
        import threading
        
        def worker():
            thumbnail_data = self.editor.get_thumbnail(video_path, time_offset)
            if thumbnail_data:
                # 在 GUI 執行緒中更新
                from PyQt5.QtWidgets import QApplication
                QApplication.postEvent(
                    self.thumbnail_view,
                    ThumbnailUpdateEvent(thumbnail_data, time_offset)
                )
        
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
    
    def browse_output_folder(self):
        """瀏覽輸出資料夾"""
        directory = QFileDialog.getExistingDirectory(
            self,
            "選擇輸出資料夾",
            str(OUTPUT_DIR / "clips")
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
            
            # 更新編輯器來源
            self.editor.set_source_file(video_path)
            
            # 新增影片到下載列表
            self.editor.add_downloaded_video(video_path)
    
    def open_output_folder(self):
        """開啟輸出資料夾"""
        output_dir = str(OUTPUT_DIR / "clips")
        if platform.system() == "Windows":
            os.startfile(output_dir)
        elif platform.system() == "Darwin":
            subprocess.run(["open", output_dir])
        else:
            subprocess.run(["xdg-open", output_dir])
    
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
        
        # 設定剪輯參數
        self.editor.set_source_file(source_path)
        self.editor.set_encoder(self.encoder_combo.currentData())
        
        # 取得設備
        device = self.device_combo.currentData()
        self.editor.set_device(device)
        
        # 設定時間
        self.editor.config.start_time = self.time_str_to_seconds(self.start_time_input.text())
        self.editor.config.end_time = self.time_str_to_seconds(self.end_time_input.text())
        
        # 設定輸出路徑
        output_path = Path(self.output_path_input.text())
        output_path.mkdir(parents=True, exist_ok=True)
        output_filename = f"clip_{source_path.stem}.mp4"
        self.editor.set_output_path(output_path / output_filename)
        
        # 停用按鈕
        self.clip_start_btn.setEnabled(False)
        self.clip_status_label.setText("正在剪輯...")
        
        # 開始剪輯
        success = self.editor.start_clip()
        if not success:
            self.clip_status_label.setText("❌ 剪輯啟動失敗")
            self.clip_start_btn.setEnabled(True)
    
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
        desc = QLabel("選擇來源影片，設定剪輯時間與參數，開始剪輯")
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
        self.source_input.textChanged.connect(self.on_source_changed)
        
        browse_btn = QPushButton("瀏覽...")
        browse_btn.setFixedWidth(80)
        browse_btn.clicked.connect(self.browse_source_file)
        
        source_layout.addWidget(source_label)
        source_layout.addWidget(self.source_input)
        source_layout.addWidget(browse_btn)
        source_frame.setLayout(source_layout)
        main_layout.addWidget(source_frame)
        
        # 時間輸入區塊
        time_frame = QFrame()
        time_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        time_layout = QFormLayout()
        
        # 時間格式驗證RegularExpression: hh:mm:ss
        time_regex = QRegExp(r"([01]?[0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])")
        time_validator = QRegExpValidator(time_regex, None)
        
        # 開始時間 (hh:mm:ss 格式)
        self.start_time_input = QLineEdit("00:00:00")
        self.start_time_input.setValidator(time_validator)
        self.start_time_input.setPlaceholderText("hh:mm:ss")
        
        # 結束時間 (hh:mm:ss 格式)
        self.end_time_input = QLineEdit("00:00:10")
        self.end_time_input.setValidator(time_validator)
        self.end_time_input.setPlaceholderText("hh:mm:ss")
        
        time_layout.addRow("開始時間:", self.start_time_input)
        time_layout.addRow("結束時間:", self.end_time_input)
        time_frame.setLayout(time_layout)
        main_layout.addWidget(time_frame)
        
        # 縮圖預覽區塊
        thumbnail_frame = QFrame()
        thumbnail_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        thumbnail_layout = QVBoxLayout()
        
        thumbnail_label = QLabel("影片縮圖預覽:")
        thumbnail_label.setStyleSheet("font-weight: bold;")
        
        # 縮圖顯示區
        self.thumbnail_view = ThumbnailView()
        self.thumbnail_view.set_main_window(self)
        self.thumbnail_view.setFixedSize(400, 225)
        self.thumbnail_scene = QGraphicsScene()
        self.thumbnail_view.setScene(self.thumbnail_scene)
        
        # 縮圖時間滑桿
        self.thumbnail_slider = QSlider(Qt.Horizontal)
        self.thumbnail_slider.setRange(0, 100)
        self.thumbnail_slider.setValue(0)
        self.thumbnail_slider.setFixedHeight(20)
        self.thumbnail_slider.setEnabled(False)
        self.thumbnail_slider.valueChanged.connect(self.update_thumbnail_preview)
        
        # 縮圖時間標籤
        self.thumbnail_time_label = QLabel("縮圖時間: 0.0 秒 / 總長度未知")
        self.thumbnail_time_label.setStyleSheet("color: #666; font-size: 12px;")
        
        # 立即更新縮圖的按鈕
        update_thumb_btn = QPushButton("更新縮圖")
        update_thumb_btn.setFixedHeight(35)
        update_thumb_btn.setEnabled(False)
        update_thumb_btn.clicked.connect(self.update_thumbnail_now)
        
        thumbnail_layout.addWidget(thumbnail_label)
        thumbnail_layout.addWidget(self.thumbnail_view)
        thumbnail_layout.addWidget(self.thumbnail_time_label)
        thumbnail_layout.addWidget(self.thumbnail_slider)
        thumbnail_layout.addWidget(update_thumb_btn)
        thumbnail_frame.setLayout(thumbnail_layout)
        main_layout.addWidget(thumbnail_frame)
        
        # 處理設備 (左) 與 編碼器選擇 (右) 並排
        device_encoder_layout = QHBoxLayout()
        device_encoder_layout.setSpacing(10)
        
        # ---- 處理設備 (左邊) ----
        device_frame = QFrame()
        device_frame.setStyleSheet("background-color: #f5f5f5; border-radius: 5px;")
        device_layout = QVBoxLayout()
        
        device_label = QLabel("處理設備:")
        device_label.setStyleSheet("font-weight: bold;")
        
        has_gpu = any(kind != "cpu" for kind, _ in self.processors)
        
        # CPU/GPU 勾選框 (沒有偵測到 GPU 時停用)
        self.cb_cpu_gpu = QCheckBox("使用 GPU 加速" if self._has_cuda() else "使用硬體加速")
        self.cb_cpu_gpu.setChecked(has_gpu)
        self.cb_cpu_gpu.setEnabled(has_gpu)
        
        # 設備下拉選單：每張 GPU 與 CPU 各一項，直接顯示型號
        self.device_combo = QComboBox()
        for kind, name in self.processors:
            self.device_combo.addItem(name, kind)
        self.device_combo.setCurrentIndex(0)
        self.device_combo.setEnabled(has_gpu)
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
        
        self.device_combo.currentIndexChanged.connect(self.on_device_selected)
        self.cb_cpu_gpu.toggled.connect(self.toggle_device_selection)
        
        # 標題與勾選框同一行，讓左右兩個下拉選單對齊
        device_header_layout = QHBoxLayout()
        device_header_layout.addWidget(device_label)
        device_header_layout.addWidget(self.cb_cpu_gpu)
        device_header_layout.addStretch()
        
        device_layout.addLayout(device_header_layout)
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
        self.clip_start_btn = QPushButton("▶ 開始剪輯")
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
        self.clip_stop_btn = QPushButton("⏹ 停止剪輯")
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
        self.clip_status_label.setStyleSheet("color: #666;")
        
        # 將所有元素放入主布局
        main_layout.addWidget(self.clip_start_btn)
        main_layout.addWidget(self.clip_stop_btn)
        main_layout.addWidget(self.clip_progress_bar)
        main_layout.addWidget(self.clip_status_label)
        
        widget.setLayout(main_layout)
        
        # 尚未輸入來源路徑，先停用開始剪輯按鈕 (輸入有效路徑後會自動啟用)
        self.clip_start_btn.setEnabled(False)
        
        return widget
    
    def create_settings_tab(self):
        """建立設定分頁"""
        widget = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(QLabel("⚙️ 設定功能\n(開發中...)", alignment=Qt.AlignCenter))
        widget.setLayout(layout)
        return widget
    
    def stop_clip_action(self):
        """停止剪輯"""
        if self.editor.is_processing():
            self.editor.stop_clip()
            self.clip_status_label.setText("正在停止...")
    
    def handle_thumbnail_update(self, event):
        """處理縮圖更新事件"""
        if isinstance(event, ThumbnailUpdateEvent):
            thumbnail_data = event.thumbnail_data
            time_offset = event.time_offset
            
            if thumbnail_data:
                # 轉換為 QImage
                image = QImage.fromData(thumbnail_data)
                if not image.isNull():
                    pixmap = QPixmap.fromImage(image)
                    self.thumbnail_scene.clear()
                    self.thumbnail_scene.addPixmap(pixmap.scaled(400, 225, aspectRatioMode=1))
                    
                    # 更新時間標籤
                    total_time = self.time_str_to_seconds(self.end_time_input.text())
                    self.thumbnail_time_label.setText(f"縮圖時間: {time_offset:.1f} 秒 / 總長度: {total_time:.1f} 秒")


def main():
    """主程式入口"""
    # 使用 Qt 自動選擇的原生桌面平台插件（Windows：windows）。

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()