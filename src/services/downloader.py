#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
影片下載服務模組
負責使用 yt-dlp 下載 YouTube 影片
"""

import os
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional, Dict, Any, List
from dataclasses import dataclass, field


@dataclass
class DownloadConfig:
    """下載配置類"""
    # 並發下載片段數
    concurrent_fragment_downloads: int = 5
    # 控制台標題
    consoletitle: bool = True
    # 播放清單提取模式
    extract_flat: str = "discard_in_playlist"
    # 片段重試次數
    fragment_retries: int = 10
    # 錯誤忽略模式
    ignoreerrors: str = "only_download"
    # 合併輸出格式
    merge_output_format: str = "mp4"
    # 格式選擇
    format: str = "bv*[vcodec!=vp9][vcodec!=vp9.2]+ba/b[vcodec!=vp9][vcodec!=vp9.2]"
    # 重試次數
    retries: int = 10
    # 是否寫入縮圖
    writethumbnail: bool = True
    # 檔名模板
    outtmpl: str = "%(track,title)s.%(ext)s"
    # 後處理器
    postprocessors: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """轉換為 yt-dlp 選項字典"""
        return {
            "concurrent_fragment_downloads": self.concurrent_fragment_downloads,
            "consoletitle": self.consoletitle,
            "extract_flat": self.extract_flat,
            "fragment_retries": self.fragment_retries,
            "ignoreerrors": self.ignoreerrors,
            "merge_output_format": self.merge_output_format,
            "format": self.format,
            "retries": self.retries,
            "writethumbnail": self.writethumbnail,
            "outtmpl": self.outtmpl,
            "postprocessors": self.postprocessors,
        }


@dataclass
class QualityOption:
    """畫質選項"""
    value: str
    label: str


# 常見的畫質選項
QUALITY_OPTIONS: List[QualityOption] = [
    QualityOption("best", "最高畫質 (Best)"),
    QualityOption("worst", "最低畫質 (Worst)"),
    QualityOption("bv*[height<=2160]", "4K (2160p)"),
    QualityOption("bv*[height<=1440]", "1440p (2K)"),
    QualityOption("bv*[height<=1080]", "1080p (Full HD)"),
    QualityOption("bv*[height<=720]", "720p (HD)"),
    QualityOption("bv*[height<=480]", "480p"),
    QualityOption("bv*[height<=360]", "360p"),
    QualityOption("bv*[height<=240]", "240p"),
]


class VideoDownloader:
    """影片下載器"""

    def __init__(self, yt_dlp_path: Path, output_dir: Path):
        """
        初始化影片下載器

        Args:
            yt_dlp_path: yt-dlp 可執行檔路徑
            output_dir: 輸出目錄路徑
        """
        self.yt_dlp_path = yt_dlp_path
        self.output_dir = output_dir
        self.download_dir = output_dir / "downloads"

        # 確保下載目錄存在
        self.download_dir.mkdir(parents=True, exist_ok=True)

        # 下載配置
        self.config = DownloadConfig()

        # 畫質選擇
        self.selected_quality: str = "best"

        # 勾選框狀態 (僅包含 UI 中實際使用的鍵)
        self.checkboxes: Dict[str, bool] = {
            "writethumbnail": True,
            "avoid_vp09": True,
            "retries": True,
            "merge_output_format": True,
        }

        # 下載狀態
        self._is_downloading = False
        self._download_thread: Optional[threading.Thread] = None
        self._progress_callback: Optional[Callable[[float, str, str], None]] = None

    def set_output_dir(self, directory: Path):
        """設定輸出目錄"""
        self.output_dir = directory
        self.download_dir = directory / "downloads"
        self.download_dir.mkdir(parents=True, exist_ok=True)

    def set_progress_callback(self, callback: Callable[[float, str, str], None]):
        """
        設定進度回調函數

        Args:
            callback: 進度回調函數 (progress: 0-100, message: str, speed: str)
        """
        self._progress_callback = callback

    def get_default_ydl_opts(self) -> Dict[str, Any]:
        """取得預設的 yt-dlp 選項"""
        opts = self.config.to_dict()

        # 設定檔案輸出路徑
        opts["outtmpl"] = str(self.download_dir / "%(title)s.%(ext)s")

        # 設定後處理器
        opts["postprocessors"] = [
            {
                "add_chapters": True,
                "add_infojson": "if_exists",
                "add_metadata": True,
                "key": "FFmpegMetadata",
            },
            {
                "already_have_thumbnail": False,
                "key": "EmbedThumbnail",
            },
            {
                "key": "FFmpegConcat",
                "only_multi_video": True,
                "when": "playlist",
            },
        ]

        return opts

    def build_ydl_opts(self) -> Dict[str, Any]:
        """根據勾選框狀態建立 yt-dlp 選項"""
        opts = self.get_default_ydl_opts()

        # 根據勾選框調整選項
        if not self.checkboxes.get("writethumbnail", True):
            opts.pop("writethumbnail", None)

        if not self.checkboxes.get("retries", True):
            opts.pop("retries", None)

        if not self.checkboxes.get("merge_output_format", True):
            opts.pop("merge_output_format", None)

        # 設定畫質
        # 如果勾選了 avoid_vp09，使用內建的VP09排除格式
        if self.checkboxes.get("avoid_vp09", True):
            # 使用避免 VP09 編碼的格式
            if self.selected_quality == "best":
                opts["format"] = "bv*[vcodec!=vp9][vcodec!=vp9.2]+ba/b[vcodec!=vp9][vcodec!=vp9.2]"
            else:
                # 使用者選擇的畫質，並排除 VP09
                opts["format"] = f"{self.selected_quality}/bv*[vcodec!=vp9][vcodec!=vp9.2]+ba/b[vcodec!=vp9][vcodec!=vp9.2]"
        elif self.selected_quality:
            opts["format"] = self.selected_quality

        return opts

    def _download_worker(self, url: str):
        """下載工作線程"""
        try:
            import yt_dlp

            # 建立選項
            opts = self.build_ydl_opts()

            # 建立進度回調
            def progress_hook(d):
                if d["status"] == "downloading":
                    progress = d.get("_percent_str", "0%")
                    speed = d.get("_speed_str", "0 MB/s")
                    message = d.get("filename", "正在下載...")

                    # 移除 % 符號並轉換為小數
                    progress_val = float(progress.replace("%", ""))
                    self._progress_callback(progress_val, message, speed)

                elif d["status"] == "finished":
                    self._progress_callback(100, "下載完成!", "完成")

            opts["progress_hooks"] = [progress_hook]

            # 下載影片
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])

        except Exception as e:
            self._progress_callback(0, f"下載失敗: {e}", "失敗")
        finally:
            self._is_downloading = False

    def download(self, url: str) -> bool:
        """
        下載影片

        Args:
            url: 影片 URL

        Returns:
            bool: 是否成功下載
        """
        if self._is_downloading:
            return False

        if not self.yt_dlp_path.exists():
            self._progress_callback(0, "yt-dlp 未安裝", "失敗")
            return False

        # 使用 yt-dlp Python API 下載
        self._is_downloading = True

        self._download_thread = threading.Thread(
            target=self._download_worker,
            args=(url,),
            daemon=True
        )
        self._download_thread.start()

        return True

    def download_with_exe(self, url: str) -> bool:
        """
        使用執行檔下載影片 (用於即時進度顯示)

        Args:
            url: 影片 URL

        Returns:
            bool: 是否成功下載
        """
        if self._is_downloading:
            return False

        if not self.yt_dlp_path.exists():
            self._progress_callback(0, "yt-dlp 未安裝", "失敗")
            return False

        self._is_downloading = True

        # 使用子程序下載
        def run_process():
            try:
                opts = self.build_ydl_opts()

                # 建立命令
                cmd = [str(self.yt_dlp_path)]

                # 加入選項
                if opts.get("format"):
                    cmd.extend(["-f", opts["format"]])

                if opts.get("outtmpl"):
                    cmd.extend(["-o", opts["outtmpl"]])

                if opts.get("writethumbnail"):
                    cmd.append("--write-thumbnail")

                if opts.get("retries"):
                    cmd.extend(["--retries", str(opts["retries"])])

                if opts.get("fragment_retries"):
                    cmd.extend(["--fragment-retries", str(opts["fragment_retries"])])

                if opts.get("ignoreerrors"):
                    cmd.append("--ignore-errors")

                # 加入 URL
                cmd.append(url)

                # 執行下載
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True
                )

                # 讀取輸出 (簡化版，實際應該解析 progresses)
                stdout, stderr = process.communicate()

                if process.returncode == 0:
                    self._progress_callback(100, "下載完成!", "完成")
                else:
                    self._progress_callback(0, f"下載失敗: {stderr}", "失敗")

            except Exception as e:
                self._progress_callback(0, f"下載失敗: {e}", "失敗")
            finally:
                self._is_downloading = False

        self._download_thread = threading.Thread(target=run_process, daemon=True)
        self._download_thread.start()

        return True

    def stop_download(self):
        """停止下載"""
        # 注意：這裡僅標記停止，實際子程序需要額外處理
        self._is_downloading = False

    def is_downloading(self) -> bool:
        """檢查是否正在下載"""
        return self._is_downloading

    def get_download_dir(self) -> Path:
        """取得下載目錄"""
        return self.download_dir

    def open_download_dir(self):
        """開啟下載資料夾"""
        import platform
        if platform.system() == "Windows":
            os.startfile(str(self.download_dir))
        elif platform.system() == "Darwin":
            subprocess.run(["open", str(self.download_dir)])
        else:
            subprocess.run(["xdg-open", str(self.download_dir)])


if __name__ == "__main__":
    # 測試
    downloader = VideoDownloader(
        yt_dlp_path=Path("bin/yt-dlp.exe"),
        output_dir=Path("output")
    )
    print(f"下載目錄: {downloader.download_dir}")