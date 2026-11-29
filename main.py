#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
剪輯工具箱 主程式
Video Downloader & Editor
"""

import sys
from pathlib import Path

# 設定應用程式根目錄
APP_ROOT = Path(__file__).parent.resolve()
BIN_DIR = APP_ROOT / "bin"

# 加入 src 目錄到 Python 路徑
sys.path.insert(0, str(APP_ROOT))

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout, 
    QLabel, QProgressDialog
)
from PyQt5.QtCore import Qt

from src.services.installer import ToolInstaller


class MainWindow(QMainWindow):
    """主視窗"""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("剪輯工具箱")
        self.resize(800, 600)
        
        # 初始化工具安裝器
        self.installer = ToolInstaller(BIN_DIR)
        
        # 設定進度回調
        self.installer.set_progress_callback(self.on_progress)
        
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
        layout = QVBoxLayout()
        layout.addWidget(QLabel("📥 下載影片功能\n(開發中...)", alignment=Qt.AlignCenter))
        widget.setLayout(layout)
        return widget
    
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
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()