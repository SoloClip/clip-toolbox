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
import math
import shutil
from collections import deque
from pathlib import Path
from typing import Callable, Optional, Dict, Any, List, Tuple
from dataclasses import dataclass, field
from enum import Enum


def get_gpu_vendor(name: str) -> str:
    """依所選顯示卡名稱判斷其硬體編碼後端，避免把 AMD / Intel Arc 當作 NVIDIA。"""
    value = (name or "").lower()
    if any(x in value for x in ("nvidia", "geforce", "quadro", "rtx", "gtx")):
        return "nvidia"
    if "intel" in value:
        return "intel"
    if "amd" in value or "radeon" in value:
        return "amd"
    return "unknown"


class GPUNotSupportedError(RuntimeError):
    """所選 GPU 或 FFmpeg 發行包不具備指定的視訊編碼功能。"""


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
    device_name: str = ""
    gpu_uuid: Optional[str] = None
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
        self._process = None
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

    def set_device(self, device: str, device_name: str = "", gpu_uuid: Optional[str] = None):
        """忠實使用介面選擇的設備；名稱用來選擇 GPU 廠牌，UUID 用來指定 NVIDIA 卡。"""
        self.config.device = device
        self.config.device_name = device_name
        self.config.gpu_uuid = gpu_uuid if device != "cpu" else None

    def get_duration(self, video_path: Path) -> float:
        """
        取得影片時長 (秒)
        
        Args:
            video_path: 影片路徑
            
        Returns:
            影片時長 (秒)，失敗則返回 0.0
        """
        if not video_path.exists():
            return 0.0
            
        try:
            cmd = [
                str(self.ffmpeg_path),
                "-i", str(video_path),
            ]
            
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=10
            )
            
            # 從 stderr 中解析時長
            # 格式: Duration: 00:01:23.45, start: 0.000000, bitrate: 128 kb/s
            import re
            match = re.search(r"Duration: (\d{2}:\d{2}:\d{2}\.\d{2})", result.stderr)
            if match:
                time_str = match.group(1)
                parts = time_str.split(":")
                hours, minutes, seconds = map(float, parts)
                return hours * 3600 + minutes * 60 + seconds
            return 0.0
            
        except Exception as e:
            print(f"取得影片時長失敗: {e}")
            return 0.0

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
        """建構剪輯指令：輸入選項放在 -i 前，輸出選項放在輸出路徑前。"""
        if self._cancel_event.is_set():
            return []

        input_file = self.config.source_file
        if not input_file or not input_file.is_file():
            raise ValueError("來源影片不存在")

        start = float(self.config.start_time)
        duration = float(self.config.end_time) - start
        if not math.isfinite(start) or not math.isfinite(duration) or start < 0 or duration <= 0:
            raise ValueError("無效的剪輯時間範圍")

        # -ss 是輸入尋址；重新編碼時 FFmpeg 會精確搜尋所選時間點。
        # 所有編碼器選項（包含「跟來源一致」）皆重新編碼。
        # GPU 重新編碼由選定廠牌的硬體編碼器執行；軟體解碼不代表改用 CPU 編碼。
        cmd = [str(self.ffmpeg_path), "-hide_banner", "-loglevel", "error",
               "-nostdin", "-n", "-progress", "pipe:1", "-nostats",
               "-ss", f"{start:.6f}", "-i", str(input_file),
               "-t", f"{duration:.6f}", "-map", "0:V:0", "-map", "0:a?"]

        output_file = Path(self.config.output_path or self.clips_dir / "output.mp4")
        encoder = self.config.encoder
        source_mode = encoder == "source"
        if source_mode:
            source_codec = self._get_source_video_codec(input_file)
            encoder = {"hevc": "h265"}.get(source_codec, source_codec)
            # MP4 不支援 VP8；保留影片編碼時必須改用可容納 VP8 + AAC 的 MKV。
            if encoder == "vp8" and output_file.suffix.lower() in (".mp4", ".m4v", ".mov"):
                output_file = self._unique_output_path(output_file.with_suffix(".mkv"))
                self.config.output_path = output_file
                print(f"[剪輯] VP8 保留來源編碼，輸出改用 MKV：{output_file}", flush=True)
            print(f"[剪輯] 來源影片編碼：{source_codec}；以相同編碼重新編碼", flush=True)

        opts = self._get_encoder_options(encoder, source_mode=source_mode)
        cmd.extend(opts)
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

    def _get_source_video_codec(self, video_path: Path) -> str:
        """使用 FFprobe 讀取真正的影片編碼，不將封面圖誤認為影片軌。"""
        ffprobe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        sibling = self.ffmpeg_path.with_name(ffprobe_name)
        ffprobe = str(sibling) if sibling.is_file() else shutil.which(ffprobe_name)
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        common = dict(capture_output=True, text=True, encoding="utf-8",
                      errors="replace", timeout=15, creationflags=creation_flags)
        if ffprobe:
            try:
                result = subprocess.run([
                    ffprobe, "-v", "error", "-select_streams", "V:0",
                    "-show_entries", "stream=codec_name", "-of", "json", str(video_path),
                ], **common)
                if result.returncode == 0:
                    streams = json.loads(result.stdout).get("streams", [])
                    if streams:
                        codec = streams[0].get("codec_name", "").strip().lower()
                        if codec and codec not in ("unknown", "none"):
                            return codec
                    else:
                        raise ValueError("來源檔案沒有可重新編碼的影片軌道")
            except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
                pass
        # 若發行包沒有 ffprobe，從 FFmpeg 本身的媒體資訊擷取編碼名稱。
        result = subprocess.run([str(self.ffmpeg_path), "-hide_banner", "-i", str(video_path)], **common)
        for line in result.stderr.splitlines():
            if "attached pic" in line.lower() or "thumbnail" in line.lower():
                continue
            match = re.search(r"Stream[^\r\n]*?Video:\s*([a-zA-Z0-9_]+)", line)
            if match:
                codec = match.group(1).lower()
                if codec not in ("unknown", "none"):
                    return codec
        raise ValueError("無法判斷來源影片的編碼格式；請確認 FFmpeg 能讀取該檔案")

    def _available_video_encoders(self):
        """確認 FFmpeg 發行包實際具備哪些編碼器；不等同硬體支援檢測。"""
        result = subprocess.run([
            str(self.ffmpeg_path), "-hide_banner", "-encoders",
        ], capture_output=True, text=True, encoding="utf-8", errors="replace",
           timeout=15, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if result.returncode != 0:
            raise RuntimeError("無法查詢 FFmpeg 支援的編碼器")
        return set(re.findall(r"^\s*V\S{5}\s+(\S+)", result.stdout, re.MULTILINE))

    def _get_encoder_options(self, encoder=None, source_mode=False) -> List[str]:
        """選擇相符的視訊編碼器，音訊一律重新編碼為 AAC。"""
        if encoder is None:
            encoder = self.config.encoder
            if encoder == "source":
                source_mode = True
                source_codec = self._get_source_video_codec(self.config.source_file)
                encoder = {"hevc": "h265"}.get(source_codec, source_codec)
        device = self.config.device
        device_name = self.config.device_name or ("CPU" if device == "cpu" else device)
        if device == "cpu":
            backend = "cpu"
        elif device in ("discrete_gpu", "integrated_gpu"):
            # 舊版呼叫方式沒有傳入型號時，保留原本的 NVIDIA / Intel 對應。
            backend = get_gpu_vendor(self.config.device_name) if self.config.device_name else (
                "nvidia" if device == "discrete_gpu" else "intel"
            )
        else:
            raise ValueError(f"未指定有效的處理設備：{device}")
        encoders = {
            "h264": {"cpu": "libx264", "nvidia": "h264_nvenc", "intel": "h264_qsv", "amd": "h264_amf"},
            "h265": {"cpu": "libx265", "nvidia": "hevc_nvenc", "intel": "hevc_qsv", "amd": "hevc_amf"},
            "av1": {"cpu": "libaom-av1", "nvidia": "av1_nvenc", "intel": "av1_qsv", "amd": "av1_amf"},
            "vp9": {"cpu": "libvpx-vp9", "intel": "vp9_qsv"},
            "vp8": {"cpu": "libvpx"},
            "mpeg4": {"cpu": "mpeg4"},
            "mpeg2video": {"cpu": "mpeg2video", "intel": "mpeg2_qsv"},
        }
        if encoder not in encoders:
            if device != "cpu":
                raise GPUNotSupportedError(
                    f"目前無法使用 {device_name} 編碼 {encoder.upper()}。請選擇其他 GPU 或使用 CPU；"
                    "若 CPU 也不支援此格式，請手動選擇 H.264、H.265 或 AV1。"
                )
            raise ValueError(f"來源編碼 {encoder} 尚未支援重新編碼，請手動選擇 H.264、H.265 或 AV1")
        selected = encoders[encoder].get(backend)
        if selected is None and device != "cpu":
            # 不支援時立即停止。禁止自動換用 CPU 或其他 GPU。
            raise GPUNotSupportedError(
                f"{device_name} 不支援 {encoder.upper()} 硬體編碼。請選擇其他 GPU 或使用 CPU。"
            )
        if selected is None:
            raise ValueError(f"CPU 不支援 {encoder.upper()} 編碼")

        available = self._available_video_encoders()
        # CPU 模式下，同一編碼格式可選用另一個 CPU 軟體編碼器。
        if backend == "cpu" and selected not in available and encoder == "av1" and "libsvtav1" in available:
            selected = "libsvtav1"
        if selected not in available:
            if device != "cpu":
                raise GPUNotSupportedError(
                    f"目前的 FFmpeg 缺少 {device_name} 的 {encoder.upper()} 硬體編碼器（{selected}）。"
                    "請選擇其他 GPU 或使用 CPU。"
                )
            raise ValueError(f"此 FFmpeg 發行包缺少 {encoder.upper()} 的 CPU 編碼器（{selected}）")
        print(f"[剪輯] 設定設備：{device_name}；使用編碼器：{selected}", flush=True)

        opts = ["-c:v", selected]
        if selected.endswith("_nvenc"):
            opts.extend(["-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0", "-pix_fmt", "yuv420p"])
            if self.config.gpu_uuid:
                # 子程序 CUDA_VISIBLE_DEVICES 只保留使用者選中的 NVIDIA 卡。
                opts.extend(["-gpu", "0"])
        elif selected.endswith("_amf"):
            opts.extend(["-pix_fmt", "nv12"])
        elif selected.endswith("_qsv"):
            opts.extend(["-preset", "medium", "-global_quality", "23", "-pix_fmt", "nv12"])
        elif selected == "libaom-av1":
            opts.extend(["-cpu-used", "5", "-crf", "23", "-b:v", "0", "-pix_fmt", "yuv420p"])
        elif selected == "libsvtav1":
            opts.extend(["-preset", "8", "-crf", "30", "-pix_fmt", "yuv420p"])
        elif selected == "libvpx-vp9":
            opts.extend(["-deadline", "good", "-cpu-used", "4", "-crf", "30", "-b:v", "0", "-pix_fmt", "yuv420p"])
        elif selected == "libvpx":
            opts.extend(["-deadline", "good", "-cpu-used", "4", "-crf", "10", "-b:v", "2M", "-pix_fmt", "yuv420p"])
        elif selected in ("mpeg4", "mpeg2video"):
            opts.extend(["-q:v", "3", "-pix_fmt", "yuv420p"])
        else:
            opts.extend(["-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p"])
        opts.extend(["-c:a", "aac"])
        return opts

    def _unique_output_path(self, path: Path) -> Path:
        """輸出已存在時自動加編號，不覆寫舊影片。"""
        if not path.exists():
            return path
        index = 1
        while True:
            candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
            if not candidate.exists():
                return candidate
            index += 1

    def _process_worker(self):
        """讀取 FFmpeg 的實際輸出時間與錯誤訊息。"""
        process = None
        terminal = (0.0, "剪輯失敗", "未知錯誤")
        errors = deque(maxlen=12)
        try:
            cmd = self._build_ffmpeg_cmd()
            if not cmd:
                terminal = (0.0, "已取消", "取消")
                return

            # 除錯時可直接從終端查看完整指令與 FFmpeg 真正的失敗原因。
            print("[剪輯] FFmpeg:", subprocess.list2cmdline(cmd), flush=True)
            env = os.environ.copy()
            if self.config.device != "cpu" and self.config.gpu_uuid:
                # NVENC 只看得到使用者指定的 NVIDIA 卡，不會跑到另一張卡。
                env["CUDA_VISIBLE_DEVICES"] = self.config.gpu_uuid
            process = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            self._process = process
            duration = self.config.end_time - self.config.start_time
            last_progress = -1
            with process.stdout:
                for raw_line in process.stdout:
                    if self._cancel_event.is_set():
                        break
                    line = raw_line.strip()
                    if not line:
                        continue
                    key, sep, value = line.partition("=")
                    if sep and key in ("out_time_us", "out_time_ms"):
                        # FFmpeg 的 out_time_us / out_time_ms 皆以微秒回報。
                        try:
                            seconds = int(value) / 1_000_000
                        except ValueError:
                            continue
                        progress = min(99, max(0, int(seconds / duration * 100)))
                        if progress > last_progress:
                            last_progress = progress
                            self._report_progress(float(progress), "正在剪輯...", "")
                    elif sep and re.fullmatch(r"[a-z0-9_]+", key):
                        # 其他 FFmpeg -progress 機器可讀欄位。
                        continue
                    else:
                        errors.append(line)
                        print("[FFmpeg]", line, flush=True)

            if self._cancel_event.is_set():
                terminal = (0.0, "已取消", "取消")
            else:
                return_code = process.wait()
                if return_code == 0:
                    output_path = self.config.output_path or self.clips_dir / "output.mp4"
                    terminal = (100.0, "剪輯完成!", str(output_path))
                else:
                    # Windows 某些 FFmpeg 版本的負數退出碼由 Python 讀成 unsigned DWORD。
                    normalized_code = return_code
                    if os.name == "nt" and 0x80000000 <= return_code <= 0xFFFFFFFF:
                        normalized_code = return_code - 0x100000000
                    reason = " | ".join(errors)[-350:] or "請查看終端中的 FFmpeg 訊息"
                    if self.config.device != "cpu":
                        terminal = (0.0, "剪輯失敗：GPU 無法編碼",
                                    f"所選 GPU 無法完成編碼（可能不支援或初始化失敗）。"
                                    f"請選擇其他 GPU 或使用 CPU。\nFFmpeg 退出碼: {normalized_code}；{reason}")
                    else:
                        terminal = (0.0, "剪輯失敗", f"退出碼: {normalized_code}；{reason}")

        except GPUNotSupportedError as e:
            print(f"[剪輯] GPU 不支援：{e}", flush=True)
            terminal = (0.0, "剪輯失敗：GPU 不支援", str(e))
        except Exception as e:
            print(f"[剪輯] {e}", flush=True)
            terminal = (0.0, "剪輯失敗", str(e))
        finally:
            try:
                if process is not None and process.poll() is None:
                    self._terminate_process(process)
            except Exception:
                pass
            self._is_processing = False
            self._process = None
            self._report_progress(*terminal)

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
        
        # 設定輸出路徑：保留之前成功輸出的檔案。
        output = Path(self.config.output_path or self.clips_dir / "output.mp4")
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            self.config.output_path = self._unique_output_path(output)
        except OSError as exc:
            self._report_progress(0, "剪輯失敗", str(exc))
            return False
        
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