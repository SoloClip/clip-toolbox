#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工具安裝器模組
負責下載與驗證 yt-dlp 與 FFmpeg
"""

import os
import hashlib
import re
import tempfile
import platform
import zipfile
import tarfile
import shutil
import subprocess
import stat
from urllib.parse import urlsplit
from pathlib import Path
import requests
from typing import Callable, Optional


class ToolInstaller:
    """工具安裝與管理類別"""
    
    YTDLP_URLS = {
        "Windows": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe",
        "Windows_arm64": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_arm64.exe",
        "Darwin": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_macos",
        "Linux": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux",
    }
    
    # FFmpeg 下載 URL
    # macOS arm64 使用固定版本的第三方靜態建置，由使用者端直接下載。
    # 使用 gyan.dev 提供的發行版下載 (會自動重定向到最新版本)
    FFMPEG_URLS = {
        "Windows": "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
        "Windows_arm64": "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/latest/ffmpeg-n8.1-latest-winarm64-gpl-8.1.zip",
        "Darwin_arm64": "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-arm64",
        "Darwin_x86_64": "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-x64",
        "Linux": "https://johnvansickle.com/ffmpeg/releases/ffmpeg-git-amd64-static.tar.xz",
    }
    
    FFMPEG_SHA256 = {
        "Darwin_arm64": "a90e3db6a3fd35f6074b013f948b1aa45b31c6375489d39e572bea3f18336584",
    }

    def __init__(self, target_dir: Path):
        """初始化工具安裝器"""
        self.target_dir = Path(target_dir)
        self.bin_dir = self.target_dir
        self.ffmpeg_dir = self.bin_dir / "ffmpeg"
        self.system = platform.system()
        
        self.ytdlp_key = self.system
        # macOS / Windows ARM64 架構檢查
        if self.system == "Darwin":
            self.arch = "arm64" if platform.machine() in ["arm64", "arm"] else "x86_64"
            self.ffmpeg_key = f"Darwin_{self.arch}"
        elif self.system == "Windows" and platform.machine().lower() in ("arm64", "aarch64"):
            self.ffmpeg_key = self.ytdlp_key = "Windows_arm64"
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
    
    @staticmethod
    def _version_parts(value):
        """只接受官方日期版本；用數字比較，避免文字排序與意外降級。"""
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}(?:\.\d+)*", value):
            return None
        return tuple(int(part) for part in value.split("."))

    @classmethod
    def yt_dlp_update_needed(cls, current, latest) -> bool:
        target = cls._version_parts(latest)
        installed = cls._version_parts(current)
        if target is None:
            return False
        return installed is None or installed < target

    def _read_yt_dlp_version(self, exe_path) -> Optional[str]:
        try:
            if not Path(exe_path).is_file():
                return None
            result = subprocess.run(
                [str(exe_path), "--version"],
                stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if result.returncode == 0:
                version = result.stdout.strip().splitlines()
                if version and self._version_parts(version[0].strip()) is not None:
                    return version[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    def get_yt_dlp_version(self) -> Optional[str]:
        """取得本機 yt-dlp 版本。"""
        return self._read_yt_dlp_version(self.get_yt_dlp_path())

    def get_latest_yt_dlp_version(self) -> Optional[str]:
        """優先使用 GitHub API；限流時由官方最新 Release 頁面的重新導向取得 tag。"""
        try:
            with requests.get(
                "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "VideoToolbox"},
                timeout=(5, 10),
            ) as response:
                response.raise_for_status()
                data = response.json()
            if not data.get("draft") and not data.get("prerelease"):
                tag = data.get("tag_name", "")
                if self._version_parts(tag) is not None:
                    return tag
        except Exception:
            pass

        # API 和 github.com 的 Release 頁面使用不同的端點。
        # 不直接信任 latest/download 的未固定版本內容；先取得 tag，
        # 再由 download_yt_dlp 下載同一版本的 SHA-256 清單及執行檔。
        try:
            with requests.get(
                "https://github.com/yt-dlp/yt-dlp/releases/latest",
                headers={"User-Agent": "VideoToolbox"},
                stream=True, timeout=(5, 10), allow_redirects=True,
            ) as response:
                response.raise_for_status()
                target = urlsplit(response.url)
                prefix = "/yt-dlp/yt-dlp/releases/tag/"
                if target.scheme == "https" and target.netloc == "github.com" and target.path.startswith(prefix):
                    tag = target.path[len(prefix):].rstrip("/")
                    if self._version_parts(tag) is not None:
                        return tag
        except Exception:
            pass
        return None

    def check_yt_dlp(self, check_version: bool = True) -> bool:
        """檢查 yt-dlp 是否已安裝
        
        Args:
            check_version: 是否檢查版本是否為最新
        """
        exe_name = "yt-dlp.exe" if self.system == "Windows" else "yt-dlp"
        exe_path = self.bin_dir / exe_name
        
        if not exe_path.is_file():
            return False
        if self.system != "Windows":
            # 舊版下載的 zipapp 需要系統 Python，不能用於免安裝版。
            try:
                with exe_path.open("rb") as f:
                    first = f.read(256)
                if first.startswith(b"PK") or (
                    first.startswith(b"#!") and b"python" in first.splitlines()[0].lower()
                ):
                    return False
            except OSError:
                return False

        # 如果需要檢查版本
        if check_version:
            current_version = self.get_yt_dlp_version()
            latest_version = self.get_latest_yt_dlp_version()
            
            if latest_version:
                return not self.yt_dlp_update_needed(current_version, latest_version)
        
        return True
    
    def check_ffmpeg(self) -> bool:
        """檢查 FFmpeg 是否已安裝"""
        ffmpeg_path = self.ffmpeg_dir / "ffmpeg"
        if self.system == "Windows":
            ffmpeg_path = self.ffmpeg_dir / "ffmpeg.exe"
        return ffmpeg_path.exists()
    
    def download_yt_dlp(self, version: Optional[str] = None) -> bool:
        """從官方固定 Release 安裝或更新；確認 SHA-256 及版本後原子換檔。"""
        if self.ytdlp_key not in self.YTDLP_URLS:
            self._report(0, "不支援的作業系統")
            return False

        dest_path = self.get_yt_dlp_path()
        try:
            version = version or self.get_latest_yt_dlp_version()
            if self._version_parts(version) is None:
                raise RuntimeError("無法取得 yt-dlp 官方穩定版版本")
            asset = self.YTDLP_URLS[self.ytdlp_key].rsplit("/", 1)[-1]
            base = f"https://github.com/yt-dlp/yt-dlp/releases/download/{version}/"
            self._report(0, f"正在取得 yt-dlp {version} 的官方校驗資料…")

            # 固定 tag，避免檢查版本與下載時「latest」已指向不同 Release。
            with requests.get(base + "SHA2-256SUMS", timeout=(5, 15)) as response:
                response.raise_for_status()
                checksums = response.text
            expected = None
            for line in checksums.splitlines():
                match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(\S+)", line.strip())
                if match and match.group(2) == asset:
                    expected = match.group(1).lower()
                    break
            if not expected:
                raise RuntimeError(f"官方 SHA-256 清單缺少 {asset}，已取消更新")

            # 同磁碟暫存；更新失敗絕不直接清空或覆蓋舊執行檔。
            with tempfile.TemporaryDirectory(prefix=".yt-dlp-update-", dir=self.bin_dir) as work:
                staged = Path(work) / dest_path.name
                digest = hashlib.sha256()
                downloaded = 0
                self._report(0, f"正在下載 yt-dlp {version}…")
                with requests.get(base + asset, stream=True, timeout=(5, 30)) as response:
                    response.raise_for_status()
                    try:
                        total_size = int(response.headers.get("content-length", 0))
                    except (TypeError, ValueError):
                        total_size = 0
                    if total_size > 256 * 1024 * 1024:
                        raise RuntimeError("yt-dlp 下載大小異常")
                    with staged.open("wb") as f:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            if not chunk:
                                continue
                            downloaded += len(chunk)
                            if downloaded > 256 * 1024 * 1024:
                                raise RuntimeError("yt-dlp 下載大小異常")
                            f.write(chunk)
                            digest.update(chunk)
                            if total_size > 0:
                                self._report(min(95, downloaded * 95 / total_size),
                                             f"正在下載 yt-dlp {version}…")
                if not downloaded or digest.hexdigest() != expected:
                    raise RuntimeError("yt-dlp SHA-256 驗證失敗，已保留舊版本")
                if self.system != "Windows":
                    staged.chmod(0o755)
                self._report(97, "正在驗證新版 yt-dlp…")
                actual = self._read_yt_dlp_version(staged)
                if self._version_parts(actual) != self._version_parts(version):
                    raise RuntimeError(f"新版 yt-dlp 無法正常執行或版本不符：{actual or '未知'}")
                os.replace(staged, dest_path)

            self._report(100, f"✓ yt-dlp {version} 更新完成")
            return True
        except Exception as exc:
            self._report(0, f"yt-dlp 更新失敗：{exc}")
            return False

    def download_ffmpeg(self) -> bool:
        """下載至暫存資料夾；驗證、整理完成後才安裝，避免誤刪既有檔案。"""
        if self.ffmpeg_key not in self.FFMPEG_URLS:
            self._report(0, "不支援的作業系統/架構")
            return False

        url = self.FFMPEG_URLS[self.ffmpeg_key]
        filename = url.rsplit("/", 1)[-1]
        try:
            with tempfile.TemporaryDirectory(prefix=".ffmpeg-install-", dir=self.bin_dir) as work:
                staging = Path(work)
                archive = staging / filename
                self._report(0, f"正在下載 {filename}…")
                digest = hashlib.sha256()
                limit = 1024 * 1024 * 1024  # 防止異常大小的下載耗盡磁碟。
                downloaded = 0
                response = requests.get(url, stream=True, timeout=(5, 60))
                if response.status_code == 403:
                    response.close()
                    response = requests.get(url, stream=True, timeout=(5, 60),
                                            headers={"User-Agent": "Mozilla/5.0"})
                with response:
                    response.raise_for_status()
                    try:
                        total = int(response.headers.get("content-length", 0))
                    except (ValueError, TypeError):
                        total = 0
                    if total > limit:
                        raise RuntimeError("FFmpeg 下載大小異常")
                    with archive.open("wb") as f:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            if not chunk:
                                continue
                            downloaded += len(chunk)
                            if downloaded > limit:
                                raise RuntimeError("FFmpeg 下載大小異常")
                            digest.update(chunk)
                            f.write(chunk)
                            if total > 0:
                                self._report(min(70, downloaded * 70 / total), f"下載 {filename} 中")
                if not downloaded or (total > 0 and downloaded != total):
                    raise RuntimeError("FFmpeg 下載不完整")
                expected = self.FFMPEG_SHA256.get(self.ffmpeg_key)
                if expected and digest.hexdigest().lower() != expected.lower():
                    raise RuntimeError("FFmpeg SHA-256 驗證失敗")

                prepared = staging / "prepared"
                prepared.mkdir()
                exe_name = self.get_ffmpeg_path().name
                self._report(72, "正在整理 FFmpeg…")
                if filename.endswith((".zip", ".tar.xz")):
                    self._extract_ffmpeg_binaries(archive, prepared)
                else:
                    archive.replace(prepared / exe_name)

                binary = prepared / exe_name
                if not binary.is_file():
                    raise RuntimeError("下載完成但找不到 FFmpeg 執行檔")
                if self.system != "Windows":
                    for item in prepared.iterdir():
                        if item.name in ("ffmpeg", "ffprobe", "ffplay"):
                            item.chmod(0o755)

                # 先安裝輔助檔案，再換入主執行檔。舊安裝不做遞迴刪除。
                for item in prepared.iterdir():
                    if item != binary:
                        os.replace(item, self.ffmpeg_dir / item.name)
                os.replace(binary, self.get_ffmpeg_path())

            if not self.check_ffmpeg():
                raise RuntimeError("安裝完成但找不到 FFmpeg 執行檔")
            self._report(100, "✓ FFmpeg 下載完成")
            return True
        except Exception as exc:
            self._report(0, f"FFmpeg 安裝失敗：{exc}")
            return False

    def _extract_ffmpeg_binaries(self, archive: Path, output: Path):
        """只讀取已知的一般檔案，扁平輸出；不執行 extractall 或解開連結。

        Windows 的 bin/ 結構與 Linux 靜態包的最上層目錄都可辨識；
        不依賴 Python 3.12 才普及的 tarfile extraction filter。
        """
        suffix = ".exe" if self.system == "Windows" else ""
        allowed = {name + suffix for name in ("ffmpeg", "ffprobe", "ffplay")}
        notices = {"LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "COPYING.txt", "GPLv3.txt"}
        found = set()
        max_member = 512 * 1024 * 1024

        def save(name, size, opener):
            # 忽略封存內的原始路徑，永遠只使用白名單檔名。
            leaf = name.replace("\\", "/").rsplit("/", 1)[-1]
            if leaf not in allowed | notices:
                return
            if size < 0 or size > max_member or (leaf in allowed and size == 0):
                raise RuntimeError(f"FFmpeg 封存檔大小異常：{leaf}")
            if leaf in found:
                if leaf in allowed:
                    raise RuntimeError(f"FFmpeg 封存檔包含重複執行檔：{leaf}")
                return
            with opener() as src, (output / leaf).open("xb") as dest:
                shutil.copyfileobj(src, dest, length=256 * 1024)
            if (output / leaf).stat().st_size != size:
                raise RuntimeError(f"FFmpeg 封存檔內容不完整：{leaf}")
            found.add(leaf)

        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as zf:
                for info in zf.infolist():
                    mode = info.external_attr >> 16
                    if not info.is_dir() and not stat.S_ISLNK(mode):
                        save(info.filename, info.file_size, lambda i=info: zf.open(i))
        else:
            with tarfile.open(archive, "r:xz") as tf:
                for member in tf:
                    if member.isfile():
                        save(member.name, member.size, lambda m=member: tf.extractfile(m))

        if self.get_ffmpeg_path().name not in found:
            raise RuntimeError("FFmpeg 壓縮檔沒有預期的執行檔")
        if self.system in ("Windows", "Linux") and "ffprobe" + suffix not in found:
            raise RuntimeError("FFmpeg 壓縮檔缺少 FFprobe")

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