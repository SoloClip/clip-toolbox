#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工具安裝器模組
負責下載與驗證 yt-dlp 與 FFmpeg
"""

import os
import platform
import zipfile
import tarfile
import shutil
import subprocess
from pathlib import Path
import requests
from typing import Callable, Optional


class ToolInstaller:
    """工具安裝與管理類別"""
    
    YTDLP_URLS = {
        "Windows": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe",
        "Darwin": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp",
        "Linux": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp",
    }
    
    # FFmpeg 下載 URL
    # 使用 gyan.dev 提供的發行版下載 (會自動重定向到最新版本)
    FFMPEG_URLS = {
        "Windows": "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
        "Darwin_arm64": "https://github.com/nilhcad/ffmpeg-static/releases/download/4.4.3-darwin-arm64/ffmpeg",
        "Darwin_x86_64": "https://github.com/jyn514/ffmpeg-static/releases/download/ffmpeg-5.1.2-darwin-x86_64/ffmpeg-5.1.2-darwin-x86_64.zip",
        "Linux": "https://johnvansickle.com/ffmpeg/releases/ffmpeg-git-amd64-static.tar.xz",
    }
    
    def __init__(self, target_dir: Path):
        """初始化工具安裝器"""
        self.target_dir = Path(target_dir)
        self.bin_dir = self.target_dir
        self.ffmpeg_dir = self.bin_dir / "ffmpeg"
        self.system = platform.system()
        
        # macOS 架構檢查
        if self.system == "Darwin":
            self.arch = "arm64" if platform.machine() in ["arm64", "arm"] else "x86_64"
            self.ffmpeg_key = f"Darwin_{self.arch}"
        else:
            self.ffmpeg_key = self.system
        
        # 確保目標目錄存在
        self.target_dir.mkdir(parents=True, exist_ok=True)
        self.ffmpeg_dir.mkdir(parents=True, exist_ok=True)
        
        # GUI 回調
        self._progress_callback: Optional[Callable[[float, str], None]] = None
    
    def set_progress_callback(self, callback: Callable[[float, str], None]):
        """設定進度回調函數"""
        self._progress_callback = callback
    
    def _report(self, progress: float, message: str):
        """報告進度"""
        if self._progress_callback:
            self._progress_callback(progress, message)
        else:
            print(f"{message} ({progress:.0f}%)")
    
    def get_yt_dlp_version(self) -> Optional[str]:
        """取得 yt-dlp 當前版本"""
        try:
            exe_path = self.get_yt_dlp_path()
            if not exe_path.exists():
                return None
            
            result = subprocess.run(
                [str(exe_path), "--version"],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode == 0:
                # yt-dlp --version 會輸出兩行，第一行是版本號
                version = result.stdout.strip().split('\n')[0]
                return version
            return None
        except Exception:
            return None
    
    def get_latest_yt_dlp_version(self) -> Optional[str]:
        """取得 yt-dlp 最新版本號 (透過 GitHub API)"""
        try:
            # 使用 GitHub API 取得最新的 release資訊
            response = requests.get(
                "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest",
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            return data.get("tag_name", "").lstrip("v")
        except Exception:
            return None
    
    def check_yt_dlp(self, check_version: bool = True) -> bool:
        """檢查 yt-dlp 是否已安裝
        
        Args:
            check_version: 是否檢查版本是否為最新
        """
        exe_name = "yt-dlp.exe" if self.system == "Windows" else "yt-dlp"
        exe_path = self.bin_dir / exe_name
        
        if not exe_path.exists():
            return False
        
        # 如果需要檢查版本
        if check_version:
            current_version = self.get_yt_dlp_version()
            latest_version = self.get_latest_yt_dlp_version()
            
            if current_version and latest_version:
                return current_version == latest_version
        
        return True
    
    def check_ffmpeg(self) -> bool:
        """檢查 FFmpeg 是否已安裝"""
        ffmpeg_path = self.ffmpeg_dir / "ffmpeg"
        if self.system == "Windows":
            ffmpeg_path = self.ffmpeg_dir / "ffmpeg.exe"
        return ffmpeg_path.exists()
    
    def download_yt_dlp(self) -> bool:
        """下載 yt-dlp"""
        if self.system not in self.YTDLP_URLS:
            self._report(0, "不支援的作業系統")
            return False
        
        url = self.YTDLP_URLS[self.system]
        exe_name = "yt-dlp.exe" if self.system == "Windows" else "yt-dlp"
        dest_path = self.bin_dir / exe_name
        
        try:
            self._report(0, f"正在下載 {exe_name}...")
            
            response = requests.get(url, stream=True, timeout=300)
            response.raise_for_status()
            
            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0
            chunk_size = 8192
            
            with open(dest_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=chunk_size):
                    if chunk:
                        downloaded += len(chunk)
                        f.write(chunk)
                        if total_size > 0:
                            progress = (downloaded / total_size) * 100
                            self._report(progress, f"正在下載 {exe_name}...")
            
            self._report(100, f"✓ {exe_name} 下載完成")
            
            if self.system != "Windows":
                os.chmod(str(dest_path), 0o755)
            
            return True
            
        except Exception as e:
            self._report(0, f"下載失敗: {e}")
            return False
    
    def download_ffmpeg(self) -> bool:
        """下載 FFmpeg"""
        if self.ffmpeg_key not in self.FFMPEG_URLS:
            self._report(0, "不支援的作業系統/架構")
            return False
        
        url = self.FFMPEG_URLS[self.ffmpeg_key]
        
        # 取得檔案名稱 (從 URL 最後一段取得)
        filename = url.split('/')[-1]
        
        try:
            self._report(0, f"正在下載 {filename}...")
            
            response = requests.get(url, stream=True, timeout=600)
            if response.status_code == 403:
                response = requests.get(url, stream=True, timeout=600, 
                                       headers={'User-Agent': 'Mozilla/5.0'})
            response.raise_for_status()
            
            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0
            chunk_size = 8192
            
            # 判斷檔案類型
            is_zip = url.endswith('.zip')
            is_tar = url.endswith('.tar.xz')
            
            if is_zip:
                dest_path = self.target_dir / "ffmpeg.zip"
            elif is_tar:
                dest_path = self.target_dir / "ffmpeg.tar.xz"
            else:
                # 單個檔案
                dest_path = self.ffmpeg_dir / "ffmpeg"
                if self.system == "Windows":
                    dest_path = self.ffmpeg_dir / "ffmpeg.exe"
            
            if is_zip or is_tar:
                # 寫入壓縮檔
                with open(dest_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=chunk_size):
                        if chunk:
                            downloaded += len(chunk)
                            f.write(chunk)
                            if total_size > 0:
                                self._report((downloaded / total_size) * 50, f"下載{filename}中")
                
                self._report(50, "正在安裝 FFmpeg...")
                
                # 解壓
                if is_zip:
                    with zipfile.ZipFile(dest_path, 'r') as zf:
                        zf.extractall(self.ffmpeg_dir)
                else:
                    with tarfile.open(dest_path, 'r:xz') as tf:
                        tf.extractall(self.ffmpeg_dir)
                
                # 整理檔案
                self._organize_ffmpeg()
                
                doc_path = dest_path
            else:
                # 單個檔案，直接寫入
                with open(dest_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=chunk_size):
                        if chunk:
                            downloaded += len(chunk)
                            f.write(chunk)
                            if total_size > 0:
                                self._report((downloaded / total_size) * 100, "安裝中")
                
                # 設定權限
                if self.system != "Windows":
                    os.chmod(str(dest_path), 0o755)
                
                doc_path = None
            
            # 清理
            if dest_path.exists():
                dest_path.unlink()
            
            self._report(100, "✓ FFmpeg 下載完成")
            return True
            
        except Exception as e:
            self._report(0, f"下載失敗: {e}")
            return False
    
    def _organize_ffmpeg(self):
        """整理 FFmpeg 檔案結構"""
        # 先收集目標目錄下的子目錄
        items = list(self.ffmpeg_dir.iterdir())
        
        # 如果只有一個子目錄，將其內部結構展開
        if len(items) == 1 and items[0].is_dir():
            src = items[0]
            
            # 找出包含 ffmpeg 可執行檔的目錄
            exe_name = "ffmpeg.exe" if self.system == "Windows" else "ffmpeg"
            exe_dir = None
            for item in src.iterdir():
                if item.is_dir() and (item / exe_name).exists():
                    exe_dir = item
                    break
            
            # 把檔案搬到 ffmpeg_dir 根目錄
            if exe_dir:
                for file in exe_dir.iterdir():
                    if file.is_file():
                        dest = self.ffmpeg_dir / file.name
                        if not dest.exists():
                            shutil.move(str(file), str(dest))
            
            # 移除空目錄
            shutil.rmtree(src)
        
        # 設定可執行權限
        if self.system != "Windows":
            for item in self.ffmpeg_dir.iterdir():
                if item.is_file():
                    os.chmod(str(item), 0o755)
    
    def get_yt_dlp_path(self) -> Path:
        """取得 yt-dlp 可執行檔路徑"""
        return self.bin_dir / ("yt-dlp.exe" if self.system == "Windows" else "yt-dlp")
    
    def get_ffmpeg_path(self) -> Path:
        """取得 FFmpeg 可執行檔路徑"""
        return self.ffmpeg_dir / ("ffmpeg.exe" if self.system == "Windows" else "ffmpeg")


if __name__ == "__main__":
    installer = ToolInstaller(Path("./bin"))
    print(f"yt-dlp 已安裝: {installer.check_yt_dlp()}")
    print(f"FFmpeg 已安裝: {installer.check_ffmpeg()}")