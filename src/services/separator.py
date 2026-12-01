"""本機語音／背景分離服務：Inworld Voice Isolator ONNX、DirectML 或 CPU。

原模型（含權重）：Copyright 2026 Inworld AI, Apache-2.0.
ONNX 轉換：moonbox-dev/voice-isolator-ONNX, Apache-2.0.
本服務依公開 ONNX 輸入輸出規格自行實作 STFT、重疊分段及輸出。
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

import requests

MODEL_NAME = "Inworld Voice Isolator v1"
_MODEL_REVISION = "5e165b36154dc97c53acafcad8f9b4083477231c"
_MODEL_URL = "https://huggingface.co/moonbox-dev/voice-isolator-ONNX/resolve/" + _MODEL_REVISION + "/"
_MODEL_SHA256 = "8c6f4348a4cbf8b179082bbadf0b372697c69607ad5364b41138fb047a6b3b6e"
_GPU_HINT = "請選擇其他 GPU 或使用 CPU。"
_RATE = 48000
_FFT = 2048
_HOP = 480
FORMAT_OPTIONS = [
    ("MP3（320 kbps，預設）", "mp3"),
    ("WAV（32-bit float）", "wav"),
    ("FLAC（24-bit，無損壓縮）", "flac"),
]
WINDOW_OPTIONS = [
    ("8 秒（完整品質）", 8),
    ("4 秒（較低顯存需求）", 4),
]


@dataclass(frozen=True)
class Adapter:
    index: int
    name: str
    vendor_id: int
    luid: str


@dataclass(frozen=True)
class SeparationConfig:
    source: str
    output_format: str = "mp3"
    window_seconds: int = 8
    adapter: Adapter | None = None  # None 明確表示 CPU，不是自動


def list_directml_adapters() -> list[Adapter]:
    """列舉 DXGI 原始 adapter index；不使用 Vulkan、WMI 或其他順序猜測 DML 索引。"""
    if os.name != "nt":
        return []
    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]

    class Desc(ctypes.Structure):
        _fields_ = [("Description", ctypes.c_wchar * 128),
                    ("VendorId", ctypes.c_uint32), ("DeviceId", ctypes.c_uint32),
                    ("SubSysId", ctypes.c_uint32), ("Revision", ctypes.c_uint32),
                    ("DedicatedVideoMemory", ctypes.c_size_t),
                    ("DedicatedSystemMemory", ctypes.c_size_t),
                    ("SharedSystemMemory", ctypes.c_size_t),
                    ("LuidLow", ctypes.c_uint32), ("LuidHigh", ctypes.c_int32),
                    ("Flags", ctypes.c_uint32)]

    def method(obj, index, result, *args):
        pointer = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[index]
        return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *args)(pointer)

    # IID_IDXGIFactory1
    iid = GUID.from_buffer_copy(uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    dxgi = ctypes.WinDLL("dxgi.dll")
    create = dxgi.CreateDXGIFactory1
    create.argtypes = [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    create.restype = ctypes.c_long
    factory = ctypes.c_void_p()
    hr = create(ctypes.byref(iid), ctypes.byref(factory))
    if hr < 0 or not factory:
        raise RuntimeError(f"DXGI 初始化失敗：0x{hr & 0xffffffff:08x}")
    cards = []
    try:
        enum = method(factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
        for index in range(128):
            card = ctypes.c_void_p()
            hr = enum(factory, index, ctypes.byref(card))
            if hr & 0xffffffff == 0x887A0002:  # DXGI_ERROR_NOT_FOUND
                break
            if hr < 0 or not card:
                raise RuntimeError(f"DXGI 顯卡列舉失敗：0x{hr & 0xffffffff:08x}")
            try:
                desc = Desc()
                get_desc = method(card, 10, ctypes.c_long, ctypes.POINTER(Desc))
                hr = get_desc(card, ctypes.byref(desc))
                if hr < 0:
                    raise RuntimeError(f"DXGI 讀取顯卡失敗：0x{hr & 0xffffffff:08x}")
                # DXGI_ADAPTER_FLAG_SOFTWARE / REMOTE 不當作實體 GPU。
                if not desc.Flags & 3 and desc.VendorId in (0x10DE, 0x1002, 0x8086):
                    luid = f"{desc.LuidHigh & 0xffffffff:08x}:{desc.LuidLow:08x}"
                    cards.append(Adapter(index, desc.Description, desc.VendorId, luid))
            finally:
                method(card, 2, ctypes.c_ulong)(card)
    finally:
        method(factory, 2, ctypes.c_ulong)(factory)
    return cards


class AudioSeparator:
    def __init__(self, output_dir, app_root):
        self.output_dir = Path(output_dir)
        self.app_root = Path(app_root)
        self.model_dir = self.app_root / "bin" / "models" / "voice-isolator" / "v1-fp16"
        self._callback = None
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._running = False
        self._process = None
        self._run_options = None

    def set_progress_callback(self, callback):
        self._callback = callback

    def _emit(self, percent, text, state="處理中"):
        if self._callback:
            self._callback(float(percent), text, state)

    def is_processing(self):
        with self._lock:
            return self._running

    def start(self, config, ffmpeg_path=None):
        with self._lock:
            if self._running:
                return False
            self._cancel.clear()
            self._running = True
            output = self.output_dir
            try:
                threading.Thread(target=self._run, args=(config, ffmpeg_path, output), daemon=True).start()
            except BaseException:
                self._running = False
                raise
        return True

    def stop(self):
        self._cancel.set()
        with self._lock:
            proc, run_options = self._process, self._run_options
            if run_options is not None:
                try:
                    run_options.terminate = True
                except Exception:
                    pass
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass

    def _check_cancel(self):
        if self._cancel.is_set():
            raise InterruptedError("已取消分離")

    def _download(self, relative, target, expected_hash=None, limit=200 * 1024 * 1024):
        part = target.with_suffix(target.suffix + ".part")
        h = hashlib.sha256()
        received = 0
        last_pct = -1
        try:
            with requests.get(_MODEL_URL + relative, stream=True, timeout=(10, 20)) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length", 0) or 0)
                if total > limit:
                    raise RuntimeError("模型或授權檔大小超出預期。")
                with part.open("wb") as file:
                    for chunk in response.iter_content(1024 * 1024):
                        self._check_cancel()
                        if not chunk:
                            continue
                        received += len(chunk)
                        if received > limit:
                            raise RuntimeError("模型或授權檔大小超出預期。")
                        h.update(chunk)
                        file.write(chunk)
                        if expected_hash:
                            pct = int(received * 100 / total) if total else -1
                            if pct != last_pct or total == 0:
                                last_pct = pct
                                self._emit(0, f"正在下載語音分離模型… {pct}%" if total else
                                           f"正在下載語音分離模型… {received / 1048576:.1f} MB")
                if not received or (total and received != total):
                    raise RuntimeError("下載不完整。")
            if expected_hash and h.hexdigest() != expected_hash:
                raise RuntimeError("語音分離模型 SHA-256 驗證失敗，請重試。")
            if not expected_hash:
                notice = part.read_text(encoding="utf-8")
                if ((relative == "LICENSE" and ("Apache License" not in notice or "Version 2.0" not in notice))
                        or (relative == "NOTICE" and "Inworld" not in notice)):
                    raise RuntimeError("授權檔內容不符合預期。")
            self._check_cancel()
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)

    def _model(self):
        self.model_dir.mkdir(parents=True, exist_ok=True)
        # 下載原始授權與第三方聲明，不將模型直接打包到 GitHub Release。
        for name in ("LICENSE", "NOTICE"):
            self._check_cancel()
            path = self.model_dir / name
            if not path.is_file() or not path.stat().st_size:
                self._download(name, path, limit=128 * 1024)
        model = self.model_dir / "model.onnx"
        if model.is_file():
            self._emit(0, "正在校驗本機語音分離模型…")
            h = hashlib.sha256()
            with model.open("rb") as file:
                for chunk in iter(lambda: file.read(1024 * 1024), b""):
                    self._check_cancel()
                    h.update(chunk)
            if h.hexdigest() == _MODEL_SHA256:
                return model
        self._download("fp16/model.onnx", model, _MODEL_SHA256)
        return model

    @staticmethod
    def _ffmpeg(path):
        if path and Path(path).is_file():
            return str(Path(path).resolve())
        executable = shutil.which(str(path or "ffmpeg"))
        if not executable:
            raise RuntimeError("找不到 FFmpeg，請先完成工具安裝。")
        return executable

    def _execute(self, argv, work):
        self._check_cancel()
        # stderr 放檔案，不會因管線塞滿而死鎖。
        with (work / "ffmpeg.log").open("wb+") as log:
            with self._lock:
                self._check_cancel()
                proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=log, cwd=str(work),
                                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                self._process = proc
            try:
                while proc.poll() is None:
                    if self._cancel.wait(0.1):
                        proc.kill()
                        break
                code = proc.wait()
                self._check_cancel()
                if code:
                    log.seek(0, os.SEEK_END)
                    log.seek(max(0, log.tell() - 2000))
                    raise RuntimeError("FFmpeg 失敗：" + log.read().decode("utf-8", errors="replace"))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                with self._lock:
                    self._process = None

    def _provider(self, ort, adapter):
        if adapter is None:
            return ["CPUExecutionProvider"]
        try:
            if "DmlExecutionProvider" not in ort.get_available_providers():
                raise RuntimeError("未安裝可用的 DirectML 版 ONNX Runtime。")
            current = next((d for d in list_directml_adapters() if d.luid == adapter.luid), None)
            if current is None or current.name != adapter.name or current.vendor_id != adapter.vendor_id:
                raise RuntimeError("無法重新確認選定的 DXGI 顯卡。")
            # 以當次 DXGI 索引設定，不使用經過過濾的 UI 順序。
            return [("DmlExecutionProvider", {"device_id": str(current.index)}), "CPUExecutionProvider"]
        except Exception as exc:
            raise RuntimeError(f"所選顯卡無法啟用 DirectML：{exc} {_GPU_HINT}") from exc

    def _session(self, ort, model, adapter, providers, work):
        options = ort.SessionOptions()
        if adapter:
            options.enable_mem_pattern = False
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            options.enable_profiling = True
            options.profile_file_prefix = str(work / "gpu-profile")
        try:
            session = ort.InferenceSession(str(model), sess_options=options, providers=providers)
            session.disable_fallback()  # 禁止執行期整個 Session 自動切至 CPU
            expected = "DmlExecutionProvider" if adapter else "CPUExecutionProvider"
            if session.get_providers()[0] != expected:
                raise RuntimeError("實際使用的 ONNX Runtime 後端不是所選設備。")
            return session
        except Exception as exc:
            if adapter:
                raise RuntimeError(f"DirectML 模型初始化失敗：{exc} {_GPU_HINT}") from exc
            raise

    @staticmethod
    def _verify_gpu(session):
        """確認真實推論有 DirectML 工作，拒絕主模型重運算落到 CPU。
        ONNX 的張量形狀、索引、切片等輔助節點仍可在 CPU 執行。
        """
        profile = session.end_profiling()
        if not profile or not Path(profile).is_file():
            raise RuntimeError("無法取得 DirectML 推論驗證資料。" + _GPU_HINT)
        trace = Path(profile)
        try:
            events = json.loads(trace.read_text(encoding="utf-8"))
            kernels = [e.get("args", {}) for e in events
                       if e.get("cat") == "Node" and e.get("args", {}).get("provider")]
            gpu = any(k["provider"] == "DmlExecutionProvider" for k in kernels)
            heavy = ("MatMul", "Gemm", "Conv", "GRU", "LSTM", "RNN", "Attention", "Einsum")
            cpu_heavy = sorted({k.get("op_name", "?") for k in kernels
                                if k["provider"] == "CPUExecutionProvider"
                                and any(op.lower() in k.get("op_name", "").lower() for op in heavy)})
            if not gpu or cpu_heavy:
                detail = "未偵測到 GPU 推論節點" if not gpu else "主模型部分運算無法使用 GPU：" + ", ".join(cpu_heavy)
                raise RuntimeError(f"DirectML 不支援目前的推論配置（{detail}）。{_GPU_HINT}")
        finally:
            trace.unlink(missing_ok=True)

    def _infer(self, np, ort, session, mono):
        # 輸入規格：48kHz 單聲道，中心 STFT、2048 FFT、480 hop、週期 Hann。
        window = np.hanning(_FFT + 1)[:-1].astype(np.float32)
        pad = _FFT // 2
        padded = np.pad(mono, (pad, pad), mode="reflect" if len(mono) > pad else "constant")
        framed = np.lib.stride_tricks.sliding_window_view(padded, _FFT)[::_HOP]
        spec = np.fft.rfft(framed * window, n=_FFT, axis=1).T.astype(np.complex64)
        feed = np.ascontiguousarray(np.stack((spec.real, spec.imag), axis=-1)[None], dtype=np.float32)
        opts = ort.RunOptions()
        with self._lock:
            self._check_cancel()
            self._run_options = opts
        try:
            output = session.run(["change"], {"spec": feed}, run_options=opts)[0]
        finally:
            with self._lock:
                self._run_options = None
        self._check_cancel()
        if output.shape != feed.shape or not np.isfinite(output).all():
            raise RuntimeError("語音分離模型輸出格式不符或包含無效數值。")
        correction = output[0, :, :, 0] + 1j * output[0, :, :, 1]
        frames = np.fft.irfft(correction.T, n=_FFT, axis=1).astype(np.float32)
        # inverse STFT：逐窗重疊相加後除以 Hann 窗平方和。
        synthesis = np.zeros(_FFT + _HOP * (len(frames) - 1), dtype=np.float32)
        norm = np.zeros_like(synthesis)
        win2 = window * window
        for i, frame in enumerate(frames):
            begin = i * _HOP
            synthesis[begin:begin + _FFT] += frame * window
            norm[begin:begin + _FFT] += win2
        correction_wave = synthesis[pad:pad + len(mono)] / np.maximum(norm[pad:pad + len(mono)], 1e-11)
        if len(correction_wave) < len(mono):
            correction_wave = np.pad(correction_wave, (0, len(mono) - len(correction_wave)))
        return (mono + correction_wave).astype(np.float32)

    def _separate(self, np, ort, session, raw, voice_file, bg_file, seconds, adapter):
        count = raw.stat().st_size // 8  # 雙聲道 float32
        if count == 0 or raw.stat().st_size % 8:
            raise RuntimeError("來源沒有可分離的音訊。")
        source = np.memmap(raw, dtype="<f4", mode="r", shape=(count, 2))
        step = (seconds - (2 if seconds == 8 else 1)) * _RATE
        length = seconds * _RATE
        overlap = length - step
        pending = None
        verified = adapter is None
        try:
            with voice_file.open("wb") as vocals, bg_file.open("wb") as background:
                for start in range(0, count, step):
                    self._check_cancel()
                    end = min(count, start + length)
                    chunk = np.asarray(source[start:end], dtype=np.float32)
                    mono = chunk.mean(axis=1, dtype=np.float32)
                    # 所有主要窗固定長度；最後一窗不足時補 0，避免 DML 反覆重新編譯新 shape。
                    padded = np.pad(mono, (0, length - len(mono))) if len(mono) < length else mono
                    try:
                        estimate = self._infer(np, ort, session, padded)[:len(mono)]
                        if not verified:
                            self._verify_gpu(session)
                            verified = True
                    except Exception as exc:
                        self._check_cancel()
                        if adapter:
                            raise RuntimeError(f"DirectML 推論失敗：{exc} {_GPU_HINT}") from exc
                        raise
                    if pending is not None:
                        n = len(pending)
                        weight = np.linspace(0, 1, n, dtype=np.float32)
                        estimate[:n] = pending * (1 - weight) + estimate[:n] * weight
                    final = end == count
                    write_count = len(mono) if final else len(mono) - overlap
                    voice = estimate[:write_count]
                    # 殘差保留左右聲道：背景 + 單聲道人聲（複製至 L/R）可重建解碼後音訊。
                    residual = chunk[:write_count] - voice[:, None]
                    vocals.write(voice.astype("<f4", copy=False).tobytes())
                    background.write(residual.astype("<f4", copy=False).tobytes())
                    pending = None if final else estimate[-overlap:].copy()
                    pct = 10 + int((start + write_count) / count * 80)
                    self._emit(pct, f"正在分離語音與背景… {int((start + write_count) / count * 100)}%")
                    if final:
                        break
        finally:
            del source  # Windows 上釋放 mmap，才能刪除暫存資料夾。

    def _publish(self, source, generated, folder, fmt):
        # 兩檔配對命名，不覆蓋現有檔案，失敗／取消會清除本次建立的部分檔案。
        i = 0
        while True:
            stem = source.stem + (f" ({i})" if i else "")
            names = (folder / f"{stem}_voice.{fmt}", folder / f"{stem}_background.{fmt}")
            if not any(f.exists() for f in names):
                break
            i += 1
        created = []
        try:
            for origin, dest in zip(generated, names):
                self._check_cancel()
                with origin.open("rb") as src, dest.open("xb") as dst:
                    created.append(dest)
                    while data := src.read(1024 * 1024):
                        self._check_cancel()
                        dst.write(data)
            self._check_cancel()
            return names
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise

    def _run(self, config, ffmpeg_path, folder):
        state, message, progress = "失敗", "語音分離失敗", 0
        try:
            self._check_cancel()
            source = Path(config.source).expanduser().resolve()
            if not source.is_file():
                raise RuntimeError("來源影片或音訊不存在。")
            if config.output_format not in ("wav", "flac", "mp3") or config.window_seconds not in (4, 8):
                raise RuntimeError("輸出格式或分段設定不支援。")
            try:
                import numpy as np
                import onnxruntime as ort
            except ImportError as exc:
                raise RuntimeError("缺少 NumPy 或 ONNX Runtime，請依 requirements.txt 安裝相依套件。") from exc
            ffmpeg = self._ffmpeg(ffmpeg_path)
            self._emit(0, "正在檢查處理設備…")
            providers = self._provider(ort, config.adapter)
            model = self._model()
            self._check_cancel()
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".separation-", dir=folder) as tmp:
                work = Path(tmp)
                self._emit(5, "正在擷取來源音訊（48 kHz）…")
                raw = work / "input.f32"
                self._execute([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                               "-i", str(source), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(_RATE),
                               "-f", "f32le", str(raw)], work)
                self._emit(10, f"正在初始化模型（{config.adapter.name if config.adapter else 'CPU'}）…")
                session = self._session(ort, model, config.adapter, providers, work)
                try:
                    voice, background = work / "voice.f32", work / "background.f32"
                    self._separate(np, ort, session, raw, voice, background, config.window_seconds, config.adapter)
                finally:
                    del session
                self._check_cancel()
                self._emit(92, "正在輸出語音及背景音訊…")
                fmt = config.output_format
                enc = {"wav": ["-c:a", "pcm_f32le", "-rf64", "auto"],
                       "flac": ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"],
                       "mp3": ["-c:a", "libmp3lame", "-b:a", "320k"]}[fmt]
                files = []
                for path, channels in ((voice, 1), (background, 2)):
                    out = path.with_suffix("." + fmt)
                    self._execute([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                                   "-f", "f32le", "-ar", str(_RATE), "-ac", str(channels), "-i", str(path),
                                   *enc, str(out)], work)
                    files.append(out)
                targets = self._publish(source, files, folder, fmt)
                progress, state, message = 100, "完成", "語音分離完成：" + "、".join(p.name for p in targets)
        except InterruptedError:
            state, message = "取消", "已停止語音分離"
        except Exception as exc:
            state, message = ("取消", "已停止語音分離") if self._cancel.is_set() else ("失敗", str(exc))
        finally:
            with self._lock:
                self._process = None
                self._run_options = None
                self._running = False
            self._emit(progress, message, state)
