#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
影片剪輯服務模組
使用 FFmpeg 進行影片剪輯與轉檔
"""

import os
import subprocess
import threading
import re
import json
from pathlib import Path
from typing import Callable, Optional, Dict, Any, List, Tuple
from dataclasses import dataclass, field
from enum import Enum


class EncoderType(Enum):
    """編碼器類型"""
    H264 = "h264"
    H265 = "h265"
    AV1 = "av1"
    SOURCE = "source"
    
    @classmethod
    def get_options(cls) -> List['QualityOption']:
        """取得編碼器選項"""
        return [
            QualityOption("h264", "H.264 (兼容性最好)"),
            QualityOption("h265", "H.265 (HEVC, 更高效率)"),
            QualityOption("av1", "AV1 (最新編碼, 相對較新)"),
            QualityOption("source", "跟來源一致"),
        ]


class ProcessingDevice(Enum):
    """處理設備類型"""
    CPU = "cpu"
    INTEGRATED_GPU = "integrated_gpu"  # 內顯
    DISCRETE_GPU = "discrete_gpu"      # 獨顯
    
    @classmethod
    def get_options(cls) -> List['QualityOption']:
        """取得設備選項"""
        return [
            QualityOption("cpu", "CPU (最相容)"),
            QualityOption("integrated_gpu", "內顯 (Intel UHD/NVIDIA Optimus)"),
            QualityOption("discrete_gpu", "獨顯 (NVIDIA/AMD 專用顯卡)"),
        ]


@dataclass
class QualityOption:
    """選項類"""
    value: str
    label: str


@dataclass
class ClipConfig:
    """剪輯配置"""
    # 開始時間 (秒)
    start_time: float = 0.0
    # 結束時間 (秒)
    end_time: float = 0.0
    # 編碼器
    encoder: str = "h264"
    # 處理設備
    device: str = "discrete_gpu"
    # 輸出路徑
    output_path: Optional[Path] = None
    # 來源檔案
    source_file: Optional[Path] = None
    # 最近下載的檔案
    last_downloaded_file: Optional[Path] = None


class VideoEditor:
    """影片剪輯器"""

    def __init__(self, ffmpeg_path: Path, output_base_dir: Path):
        """
        初始化影片剪輯器
        
        Args:
            ffmpeg_path: FFmpeg 可執行檔路徑
            output_base_dir: 輸出基礎目錄
        """
        self.ffmpeg_path = Path(ffmpeg_path).resolve()
        self.output_base_dir = Path(output_base_dir)
        self.clips_dir = self.output_base_dir / "clips"
        
        # 確保目錄存在
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        
        # 剪輯配置
        self.config = ClipConfig()
        
        # 下載的影片列表 (用於自動偵測)
        self.downloaded_videos: List[Path] = []
        
        # 處理狀態
        self._is_processing = False
        self._process_thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()
        self._progress_callback: Optional[Callable[[float, str, str], None]] = None
        
        # 獨立顯卡資訊 (用於顯示)
        self._gpu_info = self._detect_gpu_info()

    def _detect_gpu_info(self) -> Dict[str, str]:
        """偵測 GPU 資訊"""
        gpu_info = {
            "integrated": "內顯 (Intel/AMD)",
            "discrete": "獨顯 (NVIDIA/AMD)",
            "preferred": "discrete"  # 優先使用獨顯
        }
        return gpu_info

    def get_gpu_display_info(self) -> Tuple[str, str]:
        """
        取得 GPU 顯示資訊
        
        Returns:
            (GPU0顯示文字, GPU1顯示文字) - GPU1(獨顯)優先
        """
        gpu0_label = f"GPU0: {self._gpu_info['integrated']}"
        gpu1_label = f"GPU1: {self._gpu_info['discrete']} (獨顯, 優先)"
        return gpu0_label, gpu1_label

    def add_downloaded_video(self, video_path: Path):
        """
        添加下載的影片到列表
        
        Args:
            video_path: 影片檔案路徑
        """
        if video_path not in self.downloaded_videos:
            self.downloaded_videos.append(video_path)
            self.config.last_downloaded_file = video_path

    def get_downloaded_videos(self) -> List[Tuple[str, Path]]:
        """
        取得下載的影片列表
        
        Returns:
            [(標題, 路徑), ...] 的列表
        """
        videos = []
        for video_path in self.downloaded_videos:
            if video_path.exists():
                title = video_path.stem
                videos.append((title, video_path))
        return videos

    def get_last_downloaded_video(self) -> Optional[Path]:
        """取得最近下載的影片"""
        return self.config.last_downloaded_file

    def set_source_file(self, source_path: Optional[Path]):
        """設定來源影片"""
        self.config.source_file = source_path

    def set_output_path(self, output_path: Path):
        """設定輸出路徑"""
        self.config.output_path = output_path

    def set_encoder(self, encoder: str):
        """設定編碼器"""
        self.config.encoder = encoder

    def set_device(self, device: str):
        """設定處理設備"""
        self.config.device = device

    def get_thumbnail(self, video_path: Path, time_offset: float) -> Optional[bytes]:
        """
        取得影片指定時間的縮圖
        
        Args:
            video_path: 影片路徑
            time_offset: 時間偏移 (秒)
            
        Returns:
            縮圖二進位資料，失敗則返回 None
        """
        if not video_path.exists():
            return None
            
        try:
            cmd = [
                str(self.ffmpeg_path),
                "-ss", str(time_offset),
                "-i", str(video_path),
                "-vframes", "1",
                "-q:v", "2",
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "-"
            ]
            
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=10
            )
            
            if result.returncode == 0:
                return result.stdout
            return None
            
        except Exception as e:
            print(f"取得縮圖失敗: {e}")
            return None

    def set_progress_callback(self, callback: Callable[[float, str, str], None]):
        """
        設定進度回調函數
        
        Args:
            callback: 進度回調函數 (progress: 0-100, message: str, detail: str)
        """
        self._progress_callback = callback

    def _report_progress(self, progress: float, message: str, detail: str = ""):
        """回報進度"""
        if self._progress_callback is not None:
            self._progress_callback(progress, message, detail)

    def _build_ffmpeg_cmd(self) -> List[str]:
        """
        建構 FFmpeg 命令
        
        Returns:
            FFmpeg 命令參數列表
        """
        cmd = [str(self.ffmpeg_path)]
        
        # 取消事件檢查
        if self._cancel_event.is_set():
            return []
        
        # 輸入檔案
        input_file = self.config.source_file
        if input_file and input_file.exists():
            cmd.extend(["-i", str(input_file)])
        
        # 時間設定
        start = self.config.start_time
        duration = self.config.end_time - self.config.start_time
        
        if duration > 0:
            cmd.extend(["-ss", str(start), "-t", str(duration)])
        
        # 硬體加速設定
        hwaccel = ""
        if self.config.device == "discrete_gpu":
            # NVIDIA CUDA
            if self._is_cuda_available():
                hwaccel = "cuda"
        elif self.config.device == "integrated_gpu":
            # Intel QSV 或 AMD VAAPI
            hwaccel = "qsv"  # 簡化處理，使用 QSV

        # 編碼器設定
        encoder_opts = self._get_encoder_options()
        
        # 輸出設定
        output_file = self.config.output_path or self.clips_dir / "output.mp4"
        
        # 組合指令
        if hwaccel:
            cmd.extend(["-hwaccel", hwaccel])
        
        cmd.extend(encoder_opts)
        cmd.append(str(output_file))
        
        return cmd

    def _is_cuda_available(self) -> bool:
        """檢查 CUDA 是否可用"""
        try:
            result = subprocess.run(
                ["nvidia-smi"],
                capture_output=True,
                timeout=5
            )
            return result.returncode == 0
        except:
            return False

    def _get_encoder_options(self) -> List[str]:
        """
        取得編碼器選項
        
        Returns:
            FFmpeg 編碼器參數列表
        """
        encoder = self.config.encoder
        device = self.config.device
        
        opts = []
        
        # 如果使用來源編碼，直接複製
        if encoder == "source" or encoder == "h264":
            if encoder == "source":
                # 複製來源編碼
                opts.extend(["-c:v", "copy", "-c:a", "copy"])
            else:
                # 使用 h264
                if device == "discrete_gpu":
                    opts.extend(["-c:v", "h264_nvenc"])
                elif device == "integrated_gpu":
                    opts.extend(["-c:v", "h264_qsv"])
                else:
                    opts.extend(["-c:v", "libx264"])
            opts.extend(["-c:a", "aac"])
        
        elif encoder == "h265":
            if device == "discrete_gpu":
                opts.extend(["-c:v", "hevc_nvenc"])
            elif device == "integrated_gpu":
                opts.extend(["-c:v", "hevc_qsv"])
            else:
                opts.extend(["-c:v", "libx265"])
            opts.extend(["-c:a", "aac"])
        
        elif encoder == "av1":
            if device == "discrete_gpu":
                opts.extend(["-c:v", "av1_nvenc"])
            elif device == "integrated_gpu":
                opts.extend(["-c:v", "av1_qsv"])
            else:
                opts.extend(["-c:v", "libaom-av1"])
            opts.extend(["-c:a", "aac"])
        
        # 設定編碼器參數
        opts.extend([
            "-preset", "medium",
            "-crf", "23",  # 控制畫質，數值越小畫質越好
            "-pix_fmt", "yuv420p"
        ])
        
        return opts

    def _process_worker(self):
        """處理工作執行緒"""
        process = None
        try:
            cmd = self._build_ffmpeg_cmd()
            if not cmd:
                self._report_progress(0, "已取消", "取消")
                return
            
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            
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
            
            self._is_processing = True
            
            last_progress = 0
            with process.stdout:
                for raw_line in process.stdout:
                    if self._cancel_event.is_set():
                        break
                    line = raw_line.strip()
                    
                    # 解析進度資訊
                    if "frame=" in line or "time=" in line:
                        # 簡化進度計算
                        if self.config.end_time > self.config.start_time:
                            progress = min(100.0, (self.config.start_time + 
                                (process.poll() or 0) * 0.1 - self.config.start_time) / 
                                (self.config.end_time - self.config.start_time) * 100)
                            if int(progress) > last_progress:
                                self._report_progress(progress, "正在處理...", "")
                                last_progress = int(progress)
            
            # 等待結束
            if self._cancel_event.is_set():
                self._report_progress(0, "已取消", "取消")
            else:
                return_code = process.wait()
                if return_code == 0:
                    output_path = self.config.output_path or self.clips_dir / "output.mp4"
                    self._report_progress(100, "剪輯完成!", str(output_path))
                else:
                    self._report_progress(0, "剪輯失敗", f"退出碼: {return_code}")
                    
        except Exception as e:
            self._report_progress(0, f"剪輯失敗: {e}", "錯誤")
        finally:
            try:
                if process is not None and process.poll() is None:
                    self._terminate_process(process)
            except:
                pass
            self._is_processing = False
            with threading.Lock():
                self._process = None

    def _terminate_process(self, process):
        """終止處理程序"""
        import signal
        try:
            process.terminate()
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        except ProcessLookupError:
            pass

    def start_clip(self) -> bool:
        """
        開始剪輯
        
        Returns:
            True 表示已啟動剪輯
        """
        if self._is_processing:
            return False
        
        if not self.config.source_file or not self.config.source_file.exists():
            self._report_progress(0, "請選擇來源影片", "")
            return False
        
        # 設定輸出路徑
        if not self.config.output_path:
            self.config.output_path = self.clips_dir / "output.mp4"
        
        # 禁用獨顯檢查，讓使用者自行選擇
        if self.config.device == "discrete_gpu" and not self._is_cuda_available():
            # 如果沒有 NVIDIA GPU，回退到 CPU
            pass  # 讓 FFmpeg 自己處理不支援的編碼器
        
        self._cancel_event.clear()
        self._is_processing = True
        
        self._process_thread = threading.Thread(
            target=self._process_worker,
            daemon=True
        )
        try:
            self._process_thread.start()
            return True
        except Exception as e:
            self._is_processing = False
            self._report_progress(0, f"無法啟動剪輯: {e}", "")
            return False

    def stop_clip(self):
        """停止剪輯"""
        if self._is_processing:
            self._cancel_event.set()
            print("正在停止剪輯...")

    def is_processing(self) -> bool:
        """檢查是否正在處理"""
        return self._is_processing

    def get_default_output_path(self) -> Path:
        """取得預設輸出路徑"""
        return self.clips_dir

    def get_default_output_filename(self) -> str:
        """取得預設輸出檔名"""
        return "output.mp4"


if __name__ == "__main__":
    # 測試
    editor = VideoEditor(
        ffmpeg_path=Path("bin/ffmpeg/ffmpeg.exe"),
        output_base_dir=Path("output")
    )
    
    print(f"縮圖目錄: {editor.clips_dir}")
    print(f"GPU 資訊: {editor._gpu_info}")
    print(f"最後下載檔案: {editor.get_last_downloaded_video()}")