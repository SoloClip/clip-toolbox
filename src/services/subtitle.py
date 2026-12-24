"""Whisper.cpp 字幕服務：Vulkan GPU / CPU、模型下載、FFmpeg 音訊轉換及字幕輸出。"""
from __future__ import annotations

import ctypes
import ctypes.util
import csv
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import requests

# Whisper 多語言模型（語言代碼與官方 tokenizer 相同）。
LANGUAGE_OPTIONS = [
    ("中文", "zh"), ("英文", "en"), ("日文", "ja"), ("韓文", "ko"),
    ("粵語", "yue"), ("自動偵測", "auto"), ("法文", "fr"), ("德文", "de"),
    ("西班牙文", "es"), ("義大利文", "it"), ("葡萄牙文", "pt"), ("俄文", "ru"),
    ("泰文", "th"), ("越南文", "vi"), ("印尼文", "id"), ("馬來文", "ms"),
    ("菲律賓語", "tl"), ("印度文（印地語）", "hi"), ("阿拉伯文", "ar"),
    ("荷蘭文", "nl"), ("土耳其文", "tr"), ("烏克蘭文", "uk"), ("波蘭文", "pl"),
    ("瑞典文", "sv"), ("丹麥文", "da"), ("挪威文", "no"), ("芬蘭文", "fi"),
    ("希臘文", "el"), ("捷克文", "cs"), ("匈牙利文", "hu"), ("羅馬尼亞文", "ro"),
    ("希伯來文", "he"), ("波斯文", "fa"), ("孟加拉文", "bn"), ("坦米爾文", "ta"),
    ("泰盧固文", "te"), ("烏爾都文", "ur"), ("旁遮普文", "pa"), ("馬拉地文", "mr"),
    ("古吉拉特文", "gu"), ("卡納達文", "kn"), ("馬拉雅拉姆文", "ml"),
    ("尼泊爾文", "ne"), ("僧伽羅文", "si"), ("緬甸文", "my"), ("高棉文", "km"),
    ("寮文", "lo"), ("蒙古文", "mn"), ("藏文", "bo"), ("哈薩克文", "kk"),
    ("烏茲別克文", "uz"), ("亞塞拜然文", "az"), ("亞美尼亞文", "hy"),
    ("喬治亞文", "ka"), ("巴斯克文", "eu"), ("加泰隆尼亞文", "ca"),
    ("加利西亞文", "gl"), ("冰島文", "is"), ("愛沙尼亞文", "et"),
    ("拉脫維亞文", "lv"), ("立陶宛文", "lt"), ("斯洛伐克文", "sk"),
    ("斯洛維尼亞文", "sl"), ("克羅埃西亞文", "hr"), ("塞爾維亞文", "sr"),
    ("波士尼亞文", "bs"), ("保加利亞文", "bg"), ("馬其頓文", "mk"),
    ("阿爾巴尼亞文", "sq"), ("白俄羅斯文", "be"), ("威爾斯文", "cy"),
    ("盧森堡文", "lb"), ("馬爾他文", "mt"), ("拉丁文", "la"),
    ("南非荷蘭文", "af"), ("史瓦希里文", "sw"), ("阿姆哈拉文", "am"),
    ("索馬利文", "so"), ("豪薩文", "ha"), ("約魯巴文", "yo"),
    ("馬達加斯加文", "mg"), ("毛利文", "mi"), ("夏威夷文", "haw"),
    ("海地克里奧文", "ht"), ("爪哇文", "jw"), ("巽他文", "su"),
    ("普什圖文", "ps"), ("信德文", "sd"), ("塔吉克文", "tg"),
    ("土庫曼文", "tk"), ("韃靼文", "tt"), ("巴什基爾文", "ba"),
    ("布列塔尼文", "br"), ("法羅文", "fo"), ("阿薩姆文", "as"),
    ("林加拉文", "ln"), ("肖納文", "sn"), ("梵文", "sa"), ("意第緒文", "yi"),
    ("奧克語", "oc"), ("挪威新挪威語", "nn"),
]
MODEL_OPTIONS = [
    ("turbo（速度與精準度兼顧）", "turbo"),
    ("turbo Q5（低顯存）", "large-v3-turbo-q5_0"),
    ("large-v3（較高精準度）", "large-v3"),
    ("large-v3 Q5（低顯存）", "large-v3-q5_0"),
    ("large-v2", "large-v2"), ("medium", "medium"), ("small", "small"),
    ("base", "base"), ("tiny", "tiny"),
]
FORMAT_OPTIONS = [
    ("SRT（.srt）", "srt"), ("WebVTT (.vtt)", "vtt"),
    ("純文字 (.txt)", "txt"), ("TSV (.tsv)", "tsv"),
    ("JSON (.json)", "json"), ("全部格式", "all"),
]
_EXTENSIONS = ("srt", "vtt", "txt", "tsv", "json")
# 固定版號，避免每次啟動下載不同版本的可執行檔。
# Lemonade SDK 提供以 Whisper.cpp v1.8.4 建置的跨品牌 Vulkan 與 CPU 套件。
# https://github.com/lemonade-sdk/whisper.cpp-rocm/releases/tag/v1.8.4
_RELEASE_REPO = "lemonade-sdk/whisper.cpp-rocm"
_RELEASE_TAG = "v1.8.4"
_MODEL_BASE = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
_MODEL_SHA1 = {
    "tiny": "bd577a113a864445d4c299885e0cb97d4ba92b5f",
    "base": "465707469ff3a37a2b9b8d8f89f2f99de7299dac",
    "small": "55356645c2b361a969dfd0ef2c5a50d530afd8d5",
    "medium": "fd9727b6e1217c2f614f9b698455c4ffd82463b4",
    "large-v2": "0f4c8e34f21cf1a914c59d8b3ce882345ad349d6",
    "large-v3": "ad82bf6a9043ceed055076d0fd39f5f186ff8062",
    "large-v3-q5_0": "e6e2ed78495d403bef4b7cff42ef4aaadcfea8de",
    "large-v3-turbo": "4af2b29d7ec73d781377bfd1758ca957a807e941",
    "large-v3-turbo-q5_0": "e050f7970618a659205450ad97eb95a18d69c9ee",
}
_VAD_FILE = "ggml-silero-v5.1.2.bin"
_VAD_URL = "https://huggingface.co/ggml-org/silero-v5.1.2/resolve/main/" + _VAD_FILE
_VAD_SHA256 = "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf"
_GPU_HINT = "請選擇其他 GPU 或使用 CPU。"
_VENDORS = {0x10DE: "nvidia", 0x1002: "amd", 0x8086: "intel"}


@dataclass(frozen=True)
class SubtitleConfig:
    source: str
    language: str = "zh"
    model: str = "turbo"
    output_format: str = "srt"
    traditional: bool = True
    vendor: str = "cpu"
    gpu_name: str = ""
    gpu_uuid: str = ""
    ambiguous_gpu: bool = False
    vad: bool = True
    # 0 表示使用全部 CPU 執行緒；whisper-cli 自身預設只用 4 個。
    threads: int = 0
    # 自訂詞彙：提示詞讓辨識偏向這些詞；取代規則為 (錯字, 正確詞)，在輸出前套用。
    prompt_words: tuple = ()
    replacements: tuple = ()


def default_thread_count():
    """全部 CPU 執行緒（邏輯處理器）數量。"""
    return max(1, os.cpu_count() or 1)


# 取代規則的分隔符號；也接受中文輸入法常打出的全形版本。
_REPLACE_ARROWS = ("=>", "＝＞")
_CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿]")
# 與 whisper.cpp v1.8.4 tokenize() 相同的切詞規則。它以 std::regex 在 C locale 下處理 UTF-8 位元組，
# 非 ASCII 位元組不算字母或數字，因此中日文會歸入「其他符號」那一類。
_PROMPT_SPLIT = re.compile(rb"'s|'t|'re|'ve|'m|'ll|'d| ?[A-Za-z]+| ?[0-9]+| ?[^\sA-Za-z0-9]+|\s+(?!\S)|\s+")
_GGML_MAGIC = 0x67676D6C
_vocab_cache = {}


def parse_prompt_words(text):
    """每行一個提示詞；去除前後空白、略過空行，保留順序並去除重複。"""
    words = []
    for line in (text or "").splitlines():
        word = line.strip()
        if word and word not in words:
            words.append(word)
    return tuple(words)


def parse_replacements(text):
    """每行一條「錯字 => 正確詞」。回傳 (規則, 格式錯誤的行號)；右側留空表示刪除該詞。"""
    rules, errors = [], []
    for number, line in enumerate((text or "").splitlines(), 1):
        if not line.strip():
            continue
        found = [(line.find(arrow), arrow) for arrow in _REPLACE_ARROWS if arrow in line]
        if not found:
            errors.append(number)
            continue
        index, arrow = min(found)
        source, target = line[:index].strip(), line[index + len(arrow):].strip()
        if not source:
            errors.append(number)
            continue
        rules.append((source, target))
    return tuple(rules), tuple(errors)


def make_replacer(rules):
    """長詞優先、一次掃描完成取代，避免「工具／工具箱」互相干擾或 A→B→C 連鎖取代。
    同一個錯字出現多次時以最後一條為準。沒有規則時回傳 None。"""
    mapping = dict(rules)
    if not mapping:
        return None
    pattern = re.compile("|".join(re.escape(source) for source in sorted(mapping, key=len, reverse=True)))
    return lambda text: pattern.sub(lambda match: mapping[match.group(0)], text)


def build_prompt(words, language, to_simplified=None):
    """組成 Whisper 的 initial prompt。
    中文實測：Whisper 中文多輸出簡體，繁體提示詞對不上（例如「陳翊綸」0/10），轉成簡體並以
    短句包裝效果最好（10/10），代價是輸出會開始帶標點。其他語言以詞彙清單提示。"""
    if not words:
        return ""
    if language == "zh":
        convert = to_simplified or (lambda value: value)
        return "以下内容会提到" + "、".join(convert(word) for word in words) + "。"
    separator = "、" if any(_CJK.search(word) for word in words) else ", "
    return separator.join(words)


def _load_vocab(model_path):
    """讀取 ggml 模型檔中的詞表（與 whisper_model_load 相同的檔案格式），依檔案大小與修改時間快取。"""
    path = Path(model_path)
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    if key not in _vocab_cache:
        with path.open("rb") as f:
            (magic,) = struct.unpack("<I", f.read(4))
            if magic != _GGML_MAGIC:
                raise RuntimeError("Whisper 模型檔格式不正確，無法計算提示詞長度。")
            hparams = struct.unpack("<11i", f.read(44))
            n_mel, n_fft = struct.unpack("<2i", f.read(8))
            f.seek(n_mel * n_fft * 4, os.SEEK_CUR)
            (n_vocab,) = struct.unpack("<i", f.read(4))
            tokens = set()
            for _ in range(n_vocab):
                (length,) = struct.unpack("<I", f.read(4))
                tokens.add(f.read(length))
        _vocab_cache[key] = (tokens, max(map(len, tokens)), hparams[5])
    return _vocab_cache[key]


def count_prompt_tokens(model_path, prompt):
    """以 whisper.cpp 相同的方式（切詞後逐段最長比對詞表）計算提示詞的 token 數。
    回傳 (token 數, 提示詞上限)；上限為 n_text_ctx/2 - 1（扣掉 1 個 prev 標記）。"""
    tokens, longest, n_text_ctx = _load_vocab(model_path)
    count = 0
    for word in _PROMPT_SPLIT.findall(prompt.encode("utf-8")):
        i, n = 0, len(word)
        while i < n:
            for j in range(min(n, i + longest), i, -1):
                if word[i:j] in tokens:
                    count += 1
                    i = j
                    break
            else:
                i += 1  # whisper.cpp 遇到無法比對的位元組會略過，不計入 token。
    return count, n_text_ctx // 2 - 1


@dataclass(frozen=True)
class VulkanDevice:
    index: int
    name: str
    vendor: str
    kind: str = "discrete_gpu"


def list_vulkan_devices():
    """用系統 Vulkan loader 查詢實體裝置，不依賴 CUDA / PyTorch。
    index 是原生 Vulkan 枚舉索引，非 Windows 裝置管理員順序。
    """
    if sys.platform == "win32":
        lib = ctypes.WinDLL("vulkan-1.dll")
    elif sys.platform.startswith("linux"):
        lib = ctypes.CDLL(ctypes.util.find_library("vulkan") or "libvulkan.so.1")
    else:
        return []
    u32, ptr = ctypes.c_uint32, ctypes.c_void_p

    class InstanceInfo(ctypes.Structure):
        _fields_ = [
            ("sType", u32), ("pNext", ptr), ("flags", u32),
            ("pApplicationInfo", ptr), ("enabledLayerCount", u32),
            ("ppEnabledLayerNames", ptr), ("enabledExtensionCount", u32),
            ("ppEnabledExtensionNames", ptr),
        ]

    lib.vkCreateInstance.argtypes = [ctypes.POINTER(InstanceInfo), ptr, ctypes.POINTER(ptr)]
    lib.vkCreateInstance.restype = ctypes.c_int32
    lib.vkDestroyInstance.argtypes = [ptr, ptr]
    lib.vkDestroyInstance.restype = None
    lib.vkEnumeratePhysicalDevices.argtypes = [ptr, ctypes.POINTER(u32), ctypes.POINTER(ptr)]
    lib.vkEnumeratePhysicalDevices.restype = ctypes.c_int32
    lib.vkGetPhysicalDeviceProperties.argtypes = [ptr, ptr]
    lib.vkGetPhysicalDeviceProperties.restype = None
    instance = ptr()
    # VkStructureType.VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO = 1
    result = lib.vkCreateInstance(ctypes.byref(InstanceInfo(sType=1)), None, ctypes.byref(instance))
    if result != 0:
        raise RuntimeError(f"Vulkan 初始化失敗（{result}）")
    try:
        count = u32()
        if lib.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), None) != 0:
            raise RuntimeError("Vulkan 無法列出顯示卡")
        if not count.value:
            return []
        if count.value > 128:
            raise RuntimeError("Vulkan 裝置數量異常")
        devices = (ptr * count.value)()
        if lib.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), devices) != 0:
            raise RuntimeError("Vulkan 裝置清單發生變動，請重試")
        found = []
        for i, dev in enumerate(devices[:count.value]):
            # VkPhysicalDeviceProperties 的前五個 uint32 與 deviceName[256]
            # 是標準 Vulkan ABI；以足夠且對齊的緩衝區接收其餘 limits/properties。
            buffer = (ctypes.c_uint64 * 512)()
            lib.vkGetPhysicalDeviceProperties(dev, ctypes.byref(buffer))
            data = bytes(buffer)
            _, _, vendor_id, _, device_type = struct.unpack_from("=5I", data)
            # 整合、獨立 GPU；不把 llvmpipe 等 CPU 軟體 Vulkan 當作顯卡。
            if vendor_id in _VENDORS and device_type in (1, 2):
                name = data[20:276].split(b"\0", 1)[0].decode("utf-8", errors="replace")
                found.append(VulkanDevice(i, name, _VENDORS[vendor_id],
                                          "discrete_gpu" if device_type == 2 else "integrated_gpu"))
        return found
    finally:
        lib.vkDestroyInstance(instance, None)


def _normalize_gpu(name):
    name = re.sub(r"（NVIDIA 索引\s*\d+）", "", name, flags=re.I)
    name = re.sub(r"\((?:r|tm)\)|[®™]", "", name, flags=re.I)
    name = re.sub(r"\bgraphics\b", "", name, flags=re.I)
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _match_gpu(config, devices):
    wanted = _normalize_gpu(config.gpu_name)
    matches = [d for d in devices if d.vendor == config.vendor and
               wanted and _normalize_gpu(d.name) == wanted]
    if config.ambiguous_gpu or len(matches) != 1:
        names = "、".join(d.name for d in devices) or "無"
        raise RuntimeError(f"無法唯一辨識所選顯卡 {config.gpu_name}；Vulkan 可用設備：{names}。{_GPU_HINT}")
    return matches[0]


def _stamp(ms, sep=","):
    ms = max(0, int(ms))
    seconds, millis = divmod(ms, 1000)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02}:{minutes:02}:{secs:02}{sep}{millis:03}"


class SubtitleGenerator:
    def __init__(self, output_dir, app_root=None):
        self.output_dir = Path(output_dir).resolve()
        self.app_root = Path(app_root or Path.cwd()).resolve()
        self.runtime_dir = self.app_root / "bin" / "whisper.cpp" / _RELEASE_TAG
        self.model_dir = self.app_root / "bin" / "models" / "whisper.cpp"
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._process = None
        self._running = False
        self._callback = lambda progress, message, state: None
        self._verified = {}

    def set_progress_callback(self, callback):
        self._callback = callback

    def is_processing(self):
        with self._lock:
            return self._running

    def start(self, config: SubtitleConfig, ffmpeg_path=None):
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._cancel.clear()
        try:
            threading.Thread(target=self._run, args=(config, ffmpeg_path), daemon=True).start()
        except Exception:
            with self._lock:
                self._running = False
            raise
        return True

    def stop(self):
        with self._lock:
            self._cancel.set()
            process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
            # 僅在背景等待程序結束；GUI 不會卡住。
            def force_stop():
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        process.kill()
                    except OSError:
                        pass
            threading.Thread(target=force_stop, daemon=True).start()

    def _check_cancel(self):
        if self._cancel.is_set():
            raise InterruptedError()

    def _emit(self, progress, message, state="處理中"):
        self._callback(float(progress), str(message), state)

    @staticmethod
    def _simplifier():
        """提示詞轉簡體用；OpenCC 無法使用時回傳 None，提示詞維持原樣（不影響轉錄）。"""
        try:
            from opencc import OpenCC
            try:
                return OpenCC("t2s").convert
            except Exception:
                return OpenCC("t2s.json").convert
        except Exception:
            return None

    @staticmethod
    def _converter():
        try:
            from opencc import OpenCC
            try:
                return OpenCC("s2t").convert
            except Exception:
                return OpenCC("s2t.json").convert
        except Exception as exc:
            raise RuntimeError("繁體中文轉換需要 OpenCC，請安裝 opencc-python-reimplemented 或取消繁體中文選項。") from exc

    def _verify(self, path, digest, algorithm):
        if not path.is_file():
            return False
        st = path.stat()
        signature = (str(path), st.st_size, st.st_mtime_ns, digest)
        if self._verified.get(signature):
            return True
        h = hashlib.new(algorithm)
        with path.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                self._check_cancel()
                h.update(chunk)
        valid = h.hexdigest().lower() == digest.lower()
        if valid:
            self._verified[signature] = True
        return valid

    def _download(self, url, dest, label, digest, algorithm="sha256"):
        """下載到 .part，驗證雜湊後再原子替換；取消時清除不完整檔案。"""
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self._verify(dest, digest, algorithm):
            return dest
        part = dest.with_name(dest.name + ".part")
        try:
            with requests.get(url, stream=True, timeout=(15, 30),
                              headers={"User-Agent": "VideoToolbox-WhisperCpp"}) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length", 0))
                done = 0
                last_percent = -1
                h = hashlib.new(algorithm)
                with part.open("wb") as f:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        self._check_cancel()
                        if not chunk:
                            continue
                        f.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        percent = int(done * 100 / total) if total else -1
                        if percent != last_percent or not total:
                            last_percent = percent
                            status = f"{min(100, percent)}%" if total else f"{done / (1024**2):.1f} MB"
                            self._emit(0, f"正在下載{label}… {status}")
                if h.hexdigest().lower() != digest.lower() or (total and done != total):
                    raise RuntimeError(f"{label}下載不完整或雜湊驗證失敗，請重試。")
            self._check_cancel()
            os.replace(part, dest)
            st = dest.stat()
            self._verified[(str(dest), st.st_size, st.st_mtime_ns, digest)] = True
        finally:
            part.unlink(missing_ok=True)
        return dest

    @staticmethod
    def _find_binary(folder):
        exe_name = "whisper-cli.exe" if os.name == "nt" else "whisper-cli"
        candidates = sorted(folder.rglob(exe_name), key=lambda p: len(p.parts)) if folder.is_dir() else []
        return next((p.resolve() for p in candidates if p.is_file()), None)

    def _extract(self, archive, folder):
        folder.mkdir(parents=True, exist_ok=True)
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as z:
                for member in z.infolist():
                    self._check_cancel()
                    target = (folder / member.filename).resolve()
                    if not target.is_relative_to(folder.resolve()) or (member.external_attr >> 16) & 0o170000 == 0o120000:
                        raise RuntimeError("執行檔壓縮包含有不安全的路徑。")
                    z.extract(member, folder)
        else:
            with tarfile.open(archive, "r:gz") as tar:
                for member in tar:
                    self._check_cancel()
                    tar.extract(member, folder, filter="data")

    def _binary(self, backend):
        # 明確指定自備 executable 或預先放置在 bin/whisper.cpp/<backend>/。
        override = os.environ.get("WHISPER_CPP_" + backend.upper() + "_EXECUTABLE") or os.environ.get("WHISPER_CPP_EXECUTABLE")
        if override:
            path = Path(shutil.which(override) or override).expanduser().resolve()
            if not path.is_file():
                raise RuntimeError("指定的 whisper-cli 執行檔不存在：" + str(path))
            return path
        local = self._find_binary(self.app_root / "bin" / "whisper.cpp" / backend)
        if local:
            return local
        # macOS 安裝版若使用 .app/bundle，PyInstaller 的內建資源可能位於 _MEIPASS。
        # 免安裝版仍優先使用程式旁 bin/whisper.cpp/<backend>/。
        if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
            bundled = self._find_binary(Path(sys._MEIPASS) / "bin" / "whisper.cpp" / backend)
            if bundled:
                return bundled
        installed = self.runtime_dir / backend
        exe = self._find_binary(installed)
        if exe:
            return exe
        if sys.platform == "darwin":
            raise RuntimeError(
                "macOS 版本缺少預先封裝的 Whisper.cpp 執行檔。"
                "請重新下載對應 CPU 架構的完整 macOS 免安裝版。"
            )
        if os.name == "nt" and platform.machine().lower() in ("arm64", "aarch64"):
            raise RuntimeError("Windows ARM64 目前使用隨程式封裝的 CPU Whisper.cpp；請選 CPU 或重新下載完整的 ARM64 版。")
        # 不將 PATH 裡未確認後端的執行檔當作 GPU build。
        machine = platform.machine().lower()
        if machine not in ("amd64", "x86_64"):
            raise RuntimeError("目前自動安裝僅支援 Windows / Linux x64。請放入相容的 whisper-cli，或設定 WHISPER_CPP_EXECUTABLE。")
        if os.name == "nt":
            asset_name = f"whisper-{_RELEASE_TAG}-windows-{backend}-x64.zip"
        elif sys.platform.startswith("linux"):
            asset_name = f"whisper-{_RELEASE_TAG}-linux-{backend}-x86_64.tar.gz"
        else:
            raise RuntimeError("目前此作業系統需要自行提供 whisper-cli，請設定 WHISPER_CPP_EXECUTABLE。")
        self._emit(0, "正在檢查 Whisper.cpp 安裝包…")
        url = f"https://api.github.com/repos/{_RELEASE_REPO}/releases/tags/{_RELEASE_TAG}"
        with requests.get(url, timeout=(15, 30), headers={
            "Accept": "application/vnd.github+json", "User-Agent": "VideoToolbox-WhisperCpp"
        }) as response:
            response.raise_for_status()
            assets = response.json().get("assets", [])
        asset = next((a for a in assets if a.get("name") == asset_name), None)
        if not asset:
            raise RuntimeError(f"找不到 {asset_name}，請從 {_RELEASE_REPO} 的 v1.8.4 Release 手動下載並解壓至 bin/whisper.cpp/{backend}/。")
        digest = (asset.get("digest") or "").removeprefix("sha256:")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            raise RuntimeError("GitHub Release 未提供 SHA-256，為安全起見不自動安裝。請手動放入可信任的 whisper-cli。")
        # URL 僅接受 GitHub 發布的指定資產。
        download_url = asset.get("browser_download_url", "")
        if not download_url.startswith("https://github.com/") or not download_url.endswith("/" + asset_name):
            raise RuntimeError("Whisper.cpp 安裝包來源不正確。")
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=self.runtime_dir) as tmp:
            root = Path(tmp)
            archive = self._download(download_url, root / asset_name, " Whisper.cpp 執行檔", digest)
            unpack = root / "unpacked"
            self._emit(0, "正在解壓 Whisper.cpp 執行檔及函式庫…")
            self._extract(archive, unpack)
            if not self._find_binary(unpack):
                raise RuntimeError("壓縮包內沒有 whisper-cli 執行檔。")
            self._check_cancel()
            if installed.exists():
                # 殘留不完整安裝不覆蓋使用者手動放置的其他路徑。
                raise RuntimeError("運算環境資料夾已存在但不完整：" + str(installed))
            unpack.rename(installed)
        return self._find_binary(installed)

    def _model(self, key):
        model = "large-v3-turbo" if key == "turbo" else key
        filename = f"ggml-{model}.bin"
        return self._download(_MODEL_BASE + filename, self.model_dir / filename,
                              f" {model} 模型", _MODEL_SHA1[model], "sha1")

    def _vad(self):
        return self._download(_VAD_URL, self.model_dir / _VAD_FILE,
                              " Silero VAD 模型", _VAD_SHA256)

    def _ffmpeg(self, path):
        if path:
            p = Path(path)
            if p.is_file():
                return str(p.resolve())
        value = shutil.which("ffmpeg")
        if value:
            return value
        raise RuntimeError("找不到 FFmpeg，請先完成工具安裝。")

    def _run_process(self, args, cwd, env=None, on_line=None):
        self._check_cancel()
        process = subprocess.Popen(
            [str(a) for a in args], cwd=str(cwd), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        with self._lock:
            self._process = process
        logs = deque(maxlen=35)
        try:
            if self._cancel.is_set():
                self.stop()
            for raw in process.stdout:
                self._check_cancel()
                line = raw.strip()
                if line:
                    logs.append(line)
                    if on_line:
                        on_line(line)
            code = process.wait()
            self._check_cancel()
            return code, list(logs)
        finally:
            if process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    process.wait()
            process.stdout.close()
            with self._lock:
                self._process = None

    @staticmethod
    def _relative(path, work):
        # Windows 的 native CLI 有些版本不支援中文絕對路徑；工作目錄與模型
        # 在同一個專案內時，使用 ASCII 相對路徑避免中文資料夾問題。
        try:
            return os.path.relpath(path, work)
        except ValueError:
            return str(path)

    @staticmethod
    def _write_formats(document, work, formats, convert, replace=None):
        segments = document.get("transcription")
        if not isinstance(segments, list):
            raise RuntimeError("Whisper.cpp 的 JSON 缺少 transcription。")
        rows = []
        for segment in segments:
            if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
                raise RuntimeError("Whisper.cpp 字幕資料格式不正確。")
            offsets = segment.get("offsets", {})
            start, end = int(offsets["from"]), int(offsets["to"])
            if convert:
                segment["text"] = convert(segment["text"])
                for token in segment.get("tokens", []):
                    if isinstance(token, dict) and isinstance(token.get("text"), str):
                        token["text"] = convert(token["text"])
            if replace:
                # 取代規則在繁體轉換之後套用，規則可用繁體撰寫；只改整段文字，
                # token 會把詞切開，不做取代。跨段切開的詞不會被取代。
                segment["text"] = replace(segment["text"])
            text = segment["text"].strip()
            if text and end > start >= 0:
                rows.append((start, end, text))
        paths = []
        for ext in formats:
            out = work / ("subtitle." + ext)
            if ext == "srt":
                content = "\n\n".join(f"{i}\n{_stamp(a)} --> {_stamp(b)}\n{t}" for i, (a, b, t) in enumerate(rows, 1))
                out.write_text(content + ("\n" if content else ""), encoding="utf-8")
            elif ext == "vtt":
                content = "\n\n".join(f"{_stamp(a, '.')} --> {_stamp(b, '.')}\n{t}" for a, b, t in rows)
                out.write_text("WEBVTT\n\n" + content + ("\n" if content else ""), encoding="utf-8")
            elif ext == "txt":
                out.write_text("\n".join(t for _, _, t in rows) + ("\n" if rows else ""), encoding="utf-8")
            elif ext == "tsv":
                with out.open("w", encoding="utf-8", newline="") as f:
                    writer = csv.writer(f, delimiter="\t", lineterminator="\n")
                    writer.writerow(["start", "end", "text"])
                    writer.writerows(rows)
            elif ext == "json":
                out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
            paths.append(out)
        return paths

    def _publish(self, paths, stem):
        number = 0
        while True:
            name = stem if not number else f"{stem} ({number})"
            targets = [self.output_dir / (name + src.suffix) for src in paths]
            if not any(p.exists() for p in targets):
                break
            number += 1
        created = []
        try:
            for src, dst in zip(paths, targets):
                self._check_cancel()
                with src.open("rb") as reader, dst.open("xb") as writer:
                    created.append(dst)
                    shutil.copyfileobj(reader, writer)
            self._check_cancel()
        except Exception:
            for dst in created:
                dst.unlink(missing_ok=True)
            raise
        return targets

    def _run(self, config, ffmpeg_path):
        state, message, progress = "失敗", "字幕轉錄失敗", 0
        try:
            source = Path(config.source).expanduser().resolve()
            if not source.is_file():
                raise RuntimeError("來源影片或音訊不存在。")
            if config.language not in {code for _, code in LANGUAGE_OPTIONS}:
                raise RuntimeError("不支援此語言。")
            if config.model not in {code for _, code in MODEL_OPTIONS}:
                raise RuntimeError("不支援此 Whisper.cpp 模型。")
            if config.output_format not in (*_EXTENSIONS, "all"):
                raise RuntimeError("不支援此字幕格式。")
            if config.language == "yue" and config.model not in ("large-v3", "turbo", "large-v3-turbo-q5_0", "large-v3-q5_0"):
                raise RuntimeError("粵語請選用 large-v3 或 turbo 模型。")
            if config.vendor not in ("cpu", "nvidia", "amd", "intel"):
                raise RuntimeError("所選 GPU 不支援目前的 Vulkan 後端。" + _GPU_HINT)
            if isinstance(config.threads, bool) or not isinstance(config.threads, int) or config.threads < 0:
                raise RuntimeError("執行緒數必須是正整數。")
            threads = config.threads or default_thread_count()
            if not all(isinstance(word, str) for word in config.prompt_words):
                raise RuntimeError("提示詞格式不正確。")
            if not all(isinstance(rule, tuple) and len(rule) == 2 and all(isinstance(x, str) for x in rule)
                       for rule in config.replacements):
                raise RuntimeError("取代規則格式不正確。")
            replace = make_replacer(config.replacements)
            self._check_cancel()
            self._emit(0, "正在檢查 Whisper.cpp 與處理設備…")
            convert = self._converter() if config.traditional and config.language in ("zh", "yue") else None
            ffmpeg = self._ffmpeg(ffmpeg_path)
            backend = "cpu" if config.vendor == "cpu" else "vulkan"
            env = os.environ.copy()
            # 移除外部預先設定的 Vulkan mask，避免造成索引錯位；GPU 由 UI 唯一決定。
            env.pop("GGML_VK_VISIBLE_DEVICES", None)
            device = None
            if backend == "vulkan":
                try:
                    device = _match_gpu(config, list_vulkan_devices())
                except (OSError, RuntimeError) as exc:
                    raise RuntimeError(f"所選 GPU 不支援目前的 Vulkan 環境：{exc} {_GPU_HINT}") from exc
                env["GGML_VK_VISIBLE_DEVICES"] = str(device.index)
            exe = self._binary(backend)
            if not exe:
                raise RuntimeError("找不到 Whisper.cpp 執行檔。")
            model = self._model(config.model)
            prompt = build_prompt(config.prompt_words, config.language,
                                  self._simplifier() if config.language == "zh" else None)
            prompt_tokens = 0
            if prompt:
                prompt_tokens, prompt_limit = count_prompt_tokens(model, prompt)
                if prompt_tokens > prompt_limit:
                    raise RuntimeError(f"提示詞太長（{prompt_tokens} 個 token，上限 {prompt_limit}），"
                                       "請刪減部分詞彙後再試。")
            vad = self._vad() if config.vad else None
            self.output_dir.mkdir(parents=True, exist_ok=True)
            # 將暫存音訊放在模型所在資料夾，讓跨磁碟或中文輸出路徑也能使用 ASCII 模型相對路徑。
            # 最終字幕仍由 _publish 寫入使用者指定的 output_dir。
            with tempfile.TemporaryDirectory(prefix=".whisper-", dir=model.parent) as tmp:
                work = Path(tmp)
                self._emit(0, "正在透過 FFmpeg 擷取音訊…")
                code, logs = self._run_process(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                     "-i", str(source), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
                     "-c:a", "pcm_s16le", "audio.wav"], work
                )
                if code or not (work / "audio.wav").is_file():
                    raise RuntimeError("音訊擷取失敗：\n" + "\n".join(logs)[-1400:])
                # 原本的 Whisper 參數對應到 whisper.cpp；VAD 替代原版獨有的
                # hallucination_silence_threshold，並非完全等效。
                command = [
                    str(exe), "--model", self._relative(model, work), "--file", "audio.wav",
                    "--language", config.language, "--output-file", "result",
                    "--threads", str(threads),
                    "--output-json-full" if config.output_format in ("json", "all") else "--output-json",
                    "--print-progress", "--temperature", "0", "--no-fallback", "--no-speech-thold", "0.3",
                    # 沒有提示詞時不沿用前文（0），避免幻覺與重複。whisper.cpp 在 0 時連提示詞也會關閉，
                    # 因此有提示詞時把上下文設為「提示詞 token 數 + 1 個 prev 標記」：
                    # 每個視窗都只帶完整提示詞，不夾帶前一段的辨識結果。
                    "--logprob-thold", "-0.7", "--max-context", str(prompt_tokens + 1 if prompt_tokens else 0),
                    "--max-len", "42", "--split-on-word", "--suppress-nst",
                ]
                if prompt_tokens:
                    command += ["--prompt", prompt, "--carry-initial-prompt"]
                # 所選 Vulkan 實體卡經 mask 後應為 Vulkan0。CPU 模式明確禁止 GPU。
                if not device:
                    command += ["--no-gpu"]
                # GPU 只暴露指定 Vulkan 裝置，CLI 使用預設的唯一裝置 0。
                # 讓較舊的 v1.8.4 build（若未提供 --device 參數）也相容。
                if vad:
                    command += ["--vad", "--vad-model", self._relative(vad, work)]
                # Windows 需要將執行檔所在資料夾加入 PATH，以便載入附帶的 DLL。
                env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
                if sys.platform.startswith("linux"):
                    env["LD_LIBRARY_PATH"] = str(exe.parent) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
                run_command = command
                if prompt_tokens and os.name == "nt":
                    # Windows 版 whisper-cli 以系統字碼頁讀取命令列參數（例如 Big5 無法表示簡體字），
                    # 改用 UTF-8 參數檔傳入：「@檔名」且檔案每行一個參數。
                    if any(ch in arg for arg in command[1:] for ch in "\r\n"):
                        raise RuntimeError("提示詞不可包含換行。")
                    (work / "args.txt").write_text("\n".join(command[1:]), encoding="utf-8", newline="\n")
                    run_command = [command[0], "@args.txt"]
                verified = not device
                logged_gpus = {}
                vad_initializing = False
                backend_logs = deque(maxlen=18)
                silent = False
                self._emit(0, f"正在載入模型（{'Vulkan / ' + device.name if device else 'CPU'}）…")

                def gpu_error(message, extra_logs=()):
                    # 保留原始後端日誌，方便判斷是驅動、DLL、裝置選擇或模型初始化失敗。
                    detail = "\n".join(backend_logs or extra_logs)[-1400:]
                    return RuntimeError(message + _GPU_HINT +
                                        (f"\n\nWhisper.cpp 診斷（{device.name}）：\n{detail}" if detail else ""))

                def on_line(line):
                    nonlocal verified, silent, vad_initializing
                    if re.search(r"ggml_vulkan:|^\s*Vulkan\d+\s*[:=]|load_backend:|register_(?:backend|device):|"
                                 r"whisper_backend_init\w*:|whisper_model_load:.*total size|"
                                 r"whisper_init_with_params_no_state:.*(?:use gpu|gpu_device)|whisper_vad_init_from_file", line, re.I):
                        backend_logs.append(line)
                    match = re.search(r"(?:ggml_vulkan:\s*(?:Vulkan)?|^\s*Vulkan)(\d+)\s*[:=]\s*(.*?)\s*\|", line, re.I)
                    if match:
                        logged_gpus[int(match.group(1))] = match.group(2).strip()

                    # VAD（語音活動偵測）使用獨立的小模型，在 CPU 上執行是正常行為。
                    # 它會輸出與主模型相同的 "no GPU found" 日誌，不能據此判定主模型未使用 GPU。
                    if vad and re.search(r"\bwhisper_vad_init_(?:from_file(?:_with_params)?|with_params|context):", line, re.I):
                        if device and not verified:
                            raise gpu_error("Whisper.cpp 未確認主模型使用所選 Vulkan GPU，已停止。")
                        vad_initializing = True
                    if device and "whisper_backend_init_gpu:" in line and not vad_initializing:
                        if "no gpu found" in line.lower() or "failed to initialize" in line.lower():
                            raise gpu_error("所選顯卡無法啟用 Vulkan，")
                        if re.search(r"using\s+Vulkan0?\s+backend", line, re.I):
                            name = logged_gpus.get(0, "")
                            wanted = _normalize_gpu(device.name)
                            # 日誌通常額外附加驅動名稱，要求包含完整實體卡名稱。
                            if len(logged_gpus) != 1 or not wanted or wanted not in _normalize_gpu(name):
                                raise gpu_error("無法確認實際使用的 Vulkan 顯卡，已停止，")
                            verified = True
                    # VAD 初始化完成後，繼續依原規則檢查主模型的後端錯誤。
                    if re.search(r"whisper_vad_init_context:.*compute buffer|"
                                 r"whisper_vad_(?:detect_speech\w*|segments_from_\w*):|whisper_init_state:", line, re.I):
                        vad_initializing = False
                    if re.search(r"no speech (?:segments|detected)|no speech found", line, re.I):
                        silent = True
                    # 正常情況不會出現：代表提示詞 token 數計算與 Whisper.cpp 不一致，提示詞開頭會被截掉。
                    if "initial prompt is too long" in line:
                        raise RuntimeError("提示詞長度與 Whisper.cpp 計算不一致，已停止以免開頭的詞被忽略。"
                                           "請刪減提示詞後再試。\n" + line)
                    match = re.search(r"\bprogress\s*=\s*(\d{1,3})%", line, re.I)
                    if match:
                        vad_initializing = False
                        if not verified:
                            raise gpu_error("Whisper.cpp 未確認使用所選 Vulkan GPU，已停止。")
                        percent = min(98, int(match.group(1)))
                        self._emit(percent, f"正在辨識字幕… {percent}%")
                code, logs = self._run_process(run_command, work, env, on_line)
                if not verified:
                    raise gpu_error("Whisper.cpp 未確認使用所選 Vulkan GPU，", logs)
                if code:
                    detail = "\n".join(logs)[-1800:]
                    raise RuntimeError("Whisper.cpp 轉錄失敗：" + detail + ("\n" + _GPU_HINT if device else ""))
                result = work / "result.json"
                if result.is_file():
                    document = json.loads(result.read_text(encoding="utf-8-sig", errors="replace"))
                elif silent and vad:
                    document = {"result": {"language": config.language}, "transcription": []}
                else:
                    raise RuntimeError("Whisper.cpp 未產生字幕檔：" + "\n".join(logs)[-1400:])
                self._check_cancel()
                self._emit(99, "正在轉換繁體中文並輸出字幕…" if convert else "正在輸出字幕…")
                formats = _EXTENSIONS if config.output_format == "all" else (config.output_format,)
                paths = self._write_formats(document, work, formats, convert, replace)
                targets = self._publish(paths, source.stem)
                state, message, progress = "完成", "字幕輸出完成：" + "、".join(p.name for p in targets), 100
                if not document.get("transcription"):
                    message += "（未偵測到語音）"
        except InterruptedError:
            state, message = "取消", "已停止字幕轉錄"
        except Exception as exc:
            state, message = ("取消", "已停止字幕轉錄") if self._cancel.is_set() else ("失敗", str(exc))
        finally:
            with self._lock:
                self._running = False
                self._process = None
            self._emit(progress, message, state)