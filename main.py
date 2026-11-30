#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
剪輯工具箱 主程式
Video Downloader & Editor
"""

import sys
import os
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
    QSizePolicy, QScrollArea
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QIcon

from src.services.installer import ToolInstaller
from src.services.downloader import VideoDownloader, QualityOption, QUALITY_OPTIONS

class MainWindow(QMainWindow):
    """主視窗"""

    # 工作執行緒只發送訊號，不直接操作 Qt 介面。
    download_progress_signal = pyqtSignal(float, str, str)
    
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
        """建立首頁 (不檢查工具狀態，由 refresh_home_status 處理)"""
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
        self.quality_combo.setStyleSheet("""
            QComboBox {
                font-size: 14px;
                padding: 5px;
            }
        """)
        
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
    
    def create_edit_tab(self):
        """建立剪輯影片分頁"""
        widget = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(QLabel("✂️ 剪輯影片功能\n(開發中...)", alignment=Qt.AlignCenter))
        widget.setLayout(layout)
        return widget
    
    def create_settings_tab(self):
        """建立設定分頁"""
        widget = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(QLabel("⚙️ 設定功能\n(開發中...)", alignment=Qt.AlignCenter))
        widget.setLayout(layout)
        return widget


def main():
    """主程式入口"""
    # 使用 Qt 自動選擇的原生桌面平台插件（Windows：windows）。
    # 不在一般桌面程式中預設 offscreen 無視窗模式。

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()