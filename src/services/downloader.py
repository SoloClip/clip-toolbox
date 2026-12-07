#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
影片下載服務模組
透過獨立 yt-dlp 執行檔下載影片，不需要 Python yt_dlp 套件。
"""

import os
import subprocess
import threading
import re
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


@dataclass
class AudioFormatOption:
    """只下載音訊時的輸出格式"""
    value: str
    label: str
    # 優先選擇與目標相同編碼的音軌，可直接複製不必重新編碼。
    format_selector: str = "ba/b"
    # yt-dlp 只能把縮圖嵌入部分音訊容器，WAV 不支援。
    supports_thumbnail: bool = True


AUDIO_FORMAT_OPTIONS: List[AudioFormatOption] = [
    AudioFormatOption("mp3", "MP3"),
    AudioFormatOption("m4a", "M4A (AAC)", "ba[ext=m4a]/ba/b"),
    AudioFormatOption("opus", "Opus", "ba[acodec^=opus]/ba/b"),
    AudioFormatOption("flac", "FLAC"),
    AudioFormatOption("wav", "WAV (不支援嵌入縮圖)", supports_thumbnail=False),
]
DEFAULT_AUDIO_FORMAT = "mp3"


def get_audio_format_option(value: str) -> AudioFormatOption:
    """取得音訊格式設定；未知的值改用預設 MP3。"""
    for option in AUDIO_FORMAT_OPTIONS:
        if option.value == value:
            return option
    return get_audio_format_option(DEFAULT_AUDIO_FORMAT)


class VideoDownloader:
    """影片下載器"""

    def __init__(self, yt_dlp_path: Path, output_dir: Path):
        """
        初始化影片下載器

        Args:
            yt_dlp_path: yt-dlp 可執行檔路徑
            output_dir: 輸出目錄路徑
        """
        self.yt_dlp_path = Path(yt_dlp_path).resolve()
        self.output_dir = Path(output_dir)
        self.download_dir = self.output_dir / "downloads"

        # 確保下載目錄存在
        self.download_dir.mkdir(parents=True, exist_ok=True)

        # 下載配置
        self.config = DownloadConfig()

        # 畫質選擇
        self.selected_quality: str = "best"

        # 只下載音訊及其輸出格式
        self.audio_only: bool = False
        self.audio_format: str = DEFAULT_AUDIO_FORMAT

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
        
        # 用於 exe 下載的進程引用
        self._process: Optional[subprocess.Popen] = None
        self._cancel_event = threading.Event()
        self._state_lock = threading.Lock()

    def set_output_dir(self, directory: Path):
        """設定下載目錄 (接受使用者選擇的下載位置，直接設定為 download_dir)"""
        self.output_dir = Path(directory)
        self.download_dir = self.output_dir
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

        if self.audio_only:
            # 畫質、VP09 與合併格式只影響影片，音訊模式改由 FFmpeg 轉成指定格式。
            audio = get_audio_format_option(self.audio_format)
            opts["format"] = audio.format_selector
            opts["extract_audio"] = True
            opts["audio_format"] = audio.value
            opts.pop("merge_output_format", None)
            if not audio.supports_thumbnail:
                opts.pop("writethumbnail", None)
            return opts

        # 內建畫質選項需包含音訊，並遵守所選解析度上限。
        quality = self.selected_quality or "best"
        codec_filter = ""
        if self.checkboxes.get("avoid_vp09", True):
            codec_filter = "[vcodec!^=vp9][vcodec!^=vp09]"

        if quality == "best":
            opts["format"] = f"bv*{codec_filter}+ba/b{codec_filter}"
        elif quality == "worst":
            opts["format"] = f"w{codec_filter}"
        elif re.fullmatch(r"bv\*\[height<=\d+\]", quality):
            height_filter = quality[len("bv*"):]
            opts["format"] = (
                f"bv*{height_filter}{codec_filter}+ba/"
                f"b{height_filter}{codec_filter}"
            )
        else:
            # 保留自訂格式選擇器。
            opts["format"] = quality

        return opts

    def _report_progress(self, progress: float, message: str, speed: str):
        """回報進度；沒有設定回調時也可正常下載。"""
        if self._progress_callback is not None:
            self._progress_callback(progress, message, speed)

    def _build_exe_command(self, url: str) -> List[str]:
        """將原有下載設定轉成 yt-dlp CLI 參數。"""
        opts = self.build_ydl_opts()
        cmd = [
            str(self.yt_dlp_path),
            "--ignore-config",
            "--newline",
            "--progress",
            "--no-colors",
            "--encoding", "utf-8",
        ]

        options = {
            "format": "-f",
            "outtmpl": "-o",
            "concurrent_fragment_downloads": "--concurrent-fragments",
            "fragment_retries": "--fragment-retries",
            "retries": "--retries",
            "merge_output_format": "--merge-output-format",
        }
        for key, flag in options.items():
            if key in opts and opts[key] is not None and opts[key] != "":
                cmd.extend([flag, str(opts[key])])

        if opts.get("consoletitle"):
            cmd.append("--console-title")

        if opts.get("extract_audio"):
            # 0 為最高音質（MP3 為 VBR V0）；FLAC／WAV 等無損格式會忽略此值。
            cmd.extend(["-x", "--audio-format", opts["audio_format"],
                        "--audio-quality", "0"])

        if opts.get("writethumbnail"):
            cmd.append("--embed-thumbnail")
        else:
            cmd.extend(["--no-write-thumbnail", "--no-embed-thumbnail"])

        # 對應原程式的 FFmpegMetadata 與 FFmpegConcat。
        cmd.extend(["--embed-metadata", "--embed-chapters",
                    "--concat-playlist", "multi_video"])

        # 不讓 --ignore-errors 掩蓋實際失敗。
        if opts.get("ignoreerrors") in (True, "only_download"):
            cmd.append("--no-abort-on-error")
        else:
            cmd.append("--abort-on-error")

        # 如果 FFmpeg 與 yt-dlp 放在同一個 bin 目錄，
        # 優先使用專案內的 FFmpeg；否則讓 yt-dlp 從 PATH 尋找。
        ffmpeg_dir = self.yt_dlp_path.parent
        if (ffmpeg_dir / "ffmpeg.exe").is_file() or (ffmpeg_dir / "ffmpeg").is_file():
            cmd.extend(["--ffmpeg-location", str(ffmpeg_dir)])

        # 避免 URL 被解讀為其他命令列選項。
        cmd.extend(["--", url])
        return cmd

    def _download_worker(self, url: str):
        """使用獨立 yt-dlp 執行檔下載並即時讀取進度。"""
        process = None
        last_error = ""
        try:
            if self._cancel_event.is_set():
                self._report_progress(0, "下載已取消", "取消")
                return

            cmd = self._build_exe_command(url)
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"

            # 合併 stderr/stdout，避免 stderr 管線塞滿導致下載卡住。
            with self._state_lock:
                if not self._cancel_event.is_set():
                    process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                        env=env,
                        creationflags=(
                            subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                        ),
                    )
                    self._process = process

            if process is None:
                self._report_progress(0, "下載已取消", "取消")
                return

            last_progress = None
            with process.stdout:
                for raw_line in process.stdout:
                    if self._cancel_event.is_set():
                        break
                    line = raw_line.strip()
                    if "ERROR:" in line:
                        last_error = line

                    if line.startswith("[download]"):
                        percent_match = re.search(r"(\d+(?:\.\d+)?)%", line)
                        speed_match = re.search(r"\bat\s+([\d.]+\s*\w+/s)", line)
                        if percent_match:
                            progress = min(100.0, float(percent_match.group(1)))
                            speed = speed_match.group(1) if speed_match else "0 MB/s"
                            # 100% 只代表某個影音串流下載完成，合併可能仍在進行。
                            progress = min(progress, 99.0)
                            current = (progress, speed)
                            if current != last_progress:
                                self._report_progress(progress, "正在下載...", speed)
                                last_progress = current
                    elif line.startswith(("[Merger]", "[Metadata]", "[EmbedThumbnail]", "[Fixup", "[Concat]",
                                          "[ExtractAudio]", "[ThumbnailsConvertor]")):
                        self._report_progress(99, "正在處理影片／音訊...", "處理中")

            if self._cancel_event.is_set():
                self._terminate_process(process)
            return_code = process.wait()

            if self._cancel_event.is_set():
                self._report_progress(0, "下載已取消", "取消")
            elif return_code == 0 and not last_error:
                self._report_progress(100, "下載完成!", "完成")
            else:
                detail = last_error or f"yt-dlp 結束代碼：{return_code}"
                self._report_progress(0, f"下載失敗: {detail}", "失敗")
        except Exception as e:
            if self._cancel_event.is_set():
                self._report_progress(0, "下載已取消", "取消")
            else:
                self._report_progress(0, f"下載失敗: {e}", "失敗")
        finally:
            try:
                if process is not None and process.poll() is None:
                    self._terminate_process(process)
            finally:
                with self._state_lock:
                    self._process = None
                    self._is_downloading = False

    def download(self, url: str) -> bool:
        """保留原有 GUI 介面，直接使用 yt-dlp 執行檔。"""
        return self.download_with_exe(url)

    def download_with_exe(self, url: str) -> bool:
        """啟動背景下載；True 表示已啟動，結果由進度回調回報。"""
        with self._state_lock:
            if self._is_downloading:
                return False
            if not self.yt_dlp_path.is_file():
                error = f"找不到 yt-dlp 執行檔: {self.yt_dlp_path}"
            elif not url or not url.strip():
                error = "請輸入影片網址"
            else:
                error = ""
                self._cancel_event.clear()
                self._is_downloading = True
                self._process = None
                self._download_thread = threading.Thread(
                    target=self._download_worker,
                    args=(url.strip(),),
                    daemon=True,
                )
                try:
                    self._download_thread.start()
                except Exception as e:
                    self._is_downloading = False
                    error = f"無法啟動下載: {e}"

        if error:
            self._report_progress(0, error, "失敗")
            return False
        return True

    @staticmethod
    def _terminate_process(process: subprocess.Popen):
        """結束下載執行程序。"""
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            except ProcessLookupError:
                pass

    def stop_download(self):
        """要求停止下載，並終止正在執行的 yt-dlp。"""
        with self._state_lock:
            if not self._is_downloading:
                return
            self._cancel_event.set()
            process = self._process
        if process is not None:
            self._terminate_process(process)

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

    def get_recent_downloaded_files(self, limit: int = 5) -> List[Path]:
        """
        取得最近下載的檔案列表
        
        Args:
            limit: 返回的最大檔案數
            
        Returns:
            最近下載的檔案路徑列表
        """
        if not self.download_dir.exists():
            return []
        
        # 取得所有常見影片格式的檔案
        video_extensions = ['.mp4', '.mkv', '.avi', '.mov', '.webm', '.flv', '.wmv']
        files = []
        
        for ext in video_extensions:
            for file_path in self.download_dir.glob(f"*{ext}"):
                if file_path.is_file():
                    files.append((file_path, file_path.stat().st_mtime))
        
        # 按修改時間排序 (新到舊)
        files.sort(key=lambda x: x[1], reverse=True)
        
        # 返回路徑列表
        return [f[0] for f in files[:limit]]


if __name__ == "__main__":
    # 測試
    downloader = VideoDownloader(
        yt_dlp_path=Path("bin/yt-dlp.exe"),
        output_dir=Path("output")
    )
    print(f"下載目錄: {downloader.download_dir}")