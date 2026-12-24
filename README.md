# 剪輯工具箱

[![License: GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-blue.svg)](LICENSE)

一個**完全免費**且開源的剪輯工具箱，內含下載影片、剪輯影片(掐頭去尾)、背景音樂分離、AI生成字幕

本程式以Windows+NVIDIA GPU測試為主，其他平台或硬體有問題歡迎[回報](https://github.com/SoloClip/clip-toolbox/issues/new)，有任何建議也可以提出

下載連結：[點我](https://github.com/SoloClip/clip-toolbox/releases)

所有核心工作都由本機執行：下載使用 [yt-dlp](https://github.com/yt-dlp/yt-dlp)、剪輯使用 [FFmpeg](https://ffmpeg.org/)、字幕使用 [whisper.cpp](https://github.com/ggml-org/whisper.cpp)、語音分離使用 ONNX Runtime。下載影片、工具、模型及版本查詢需要連網；剪輯、字幕轉錄與語音分離皆在本機處理，不需要將選取的本機影音檔案上傳至雲端服務。

---

## 功能一覽

| 分頁 | 功能 | 底層工具 |
|------|------|----------|
| 🏠 首頁 | 顯示歡迎畫面；若 yt-dlp 或 FFmpeg 缺少，會顯示工具狀態 | — |
| 📥 下載影片 | 貼上影片／播放清單網址，選擇畫質後下載，或只下載音訊，[支援的網站一覽](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)| yt-dlp、FFmpeg |
| ✂️ 剪輯影片 | 拖曳時間軸選取區段，預覽影格，用 CPU 或 GPU 重新編碼輸出 | FFmpeg |
| 📝 字幕轉錄 | 將影片／音訊的語音辨識為字幕檔 | whisper.cpp、Silero VAD、OpenCC |
| 🎵 語音分離 | 將語音與背景音樂／環境音分離成兩個音訊檔 | Inworld Voice Isolator (ONNX) |
| ⚙️ 設定 | 記憶上次設定、查詢各元件的本機版本 | — |

### 📥 下載影片

- 畫質選項：最高畫質、最低畫質、4K (2160p)、1440p、1080p、720p、480p、360p、240p
- **只下載音訊**：可選 MP3（預設）、M4A (AAC)、Opus、FLAC、WAV；以最高音質轉檔，WAV 不支援嵌入縮圖。勾選後畫質、避免 VP09、合併格式等影片選項會停用
- 進階選項（預設皆啟用）：
  - **下載並嵌入縮圖**
  - **避免 VP09 編碼**：部分剪輯軟體無法良好支援 VP09 影片
  - **自動重試**
  - **合併格式 (mp4)**
- 同時嵌入中繼資料與章節，並以 5 個並行片段下載
- 可自訂下載位置，預設為 `output/downloads/`；提供「停止下載」按鈕與進度條

### ✂️ 剪輯影片

- 以路徑輸入框（含「瀏覽」按鈕）選擇來源影片
- **雙把手時間軸**：左把手設定開始、右把手設定結束，藍色區段為保留範圍，並即時顯示影格預覽
- 鍵盤微調：`↑` 選擇開始、`↓` 選擇結束，`←` / `→` 微調 0.1 秒（`Shift`：1 秒，`Ctrl`：0.001 秒）
- **處理設備**：列出偵測到的各 GPU 與 CPU 型號
- **編碼器**：H.264（相容性最好）、H.265 (HEVC)、AV1、跟來源一致
  - GPU 編碼依顯卡廠牌使用 NVENC（NVIDIA）、QSV（Intel）、AMF（AMD）
  - 所選 GPU 或 FFmpeg 發行包不支援該編碼時，會跳出警告，請改選其他設備或 CPU
  - 為了精準對齊所選時間點，剪輯一律重新編碼（包含「跟來源一致」，會依來源編碼重新編碼，而非 stream copy）
- 輸出預設在 `output/clips/`，檔名為 `clip_<來源檔名>.mp4`；檔案已存在時會自動加上編號（例如 `clip_影片 (1).mp4`），不會覆寫舊檔
- 預設值：編碼器為「跟來源一致」，處理設備為第一張 GPU（GPU0；沒有 GPU 時為 CPU）

### 📝 字幕轉錄

- 辨識語言：預設中文，另含英文、日文、韓文、粵語與自動偵測等多國語言；粵語僅能搭配 `turbo`、`turbo Q5`、`large-v3`、`large-v3 Q5` 模型
- Whisper 模型：`turbo`（預設）、`turbo Q5`、`large-v3`、`large-v3 Q5`、`large-v2`、`medium`、`small`、`base`、`tiny`
- 處理設備：依 Vulkan 實際偵測到的 GPU（NVIDIA / AMD / Intel）或 CPU，預設選擇 GPU0
- **CPU 執行緒數**：預設使用全部執行緒（Whisper.cpp 本身預設只用 4 個），可依需求調低，避免轉錄時其他程式變卡；使用 CPU 處理時影響最大
- **VAD 語音偵測**（Silero VAD，預設啟用）：減少靜音與背景音樂造成的錯誤字幕；若發現漏字，可取消勾選後重試
- **自訂詞彙**（兩個輸入框，可單獨使用）：
  - **提示詞**（每行一個詞）：辨識時提示 Whisper 這些詞可能出現，適合人名、品牌與專有名詞；只是提示，不保證每次都正確，和常見詞同音的詞較難改善。辨識語言為中文時會自動轉成簡體提示（Whisper 中文多輸出簡體），並會讓輸出帶有標點符號；過長時會在開始轉錄時提示刪減
  - **取代規則**（每行一條 `錯字 => 正確詞`）：辨識完成後直接取代，在繁體轉換之後套用；長詞優先、不會連鎖取代，只在同一段字幕內生效，右邊留空表示刪除
- **避免輸出簡體中文**（預設啟用）：以 OpenCC 將簡體轉為繁體；僅在辨識語言為中文或粵語時可用
- 輸出格式：SRT（預設）、WebVTT、純文字 (.txt)、TSV、JSON、全部格式
- 輸出預設在 `output/subtitle/`，檔名為 `<來源檔名>.<格式>`，已存在時會自動加上編號；來源檔案必須含有音訊軌

### 🎵 語音分離

- 使用 **Inworld Voice Isolator v1**（ONNX、FP16）模型，在本機將語音與背景音樂／環境音分離
- 輸出兩個檔案：`<檔名>_voice.<格式>`（單聲道語音）與 `<檔名>_background.<格式>`（雙聲道背景）
- 音訊格式：MP3（320 kbps，預設）、WAV（32-bit float）、FLAC（24-bit）
- 處理分段：8 秒（完整品質，原模型建議）或 4 秒（降低顯存需求，品質可能略降）
- 處理設備：Windows 可選 DirectML GPU；Linux / macOS 目前使用 CPU
- 首次使用會下載約 129 MB 的固定版本模型，儲存於 `bin/models/voice-isolator/`
- 輸出預設在 `output/separation/`
- ⚠️ 適合影片對話與錄音，**不保證**將歌曲中所有演唱聲完全移除

### ⚙️ 設定

- **記憶上次設定**（預設啟用）：自動儲存並在下次開啟時還原各分頁的畫質、設備、編碼器、語言、模型、格式、勾選選項與輸出資料夾；**不會**記憶影片網址、來源檔案與剪輯時間軸。處理設備依實際顯卡的識別資訊還原，找不到原本的顯卡時會要求重新選擇，不會自動改用其他設備。設定檔的實際位置會顯示在設定頁
- **元件版本**：開啟分頁時（或按「重新整理」）查詢本機的 yt-dlp、FFmpeg、FFprobe、Whisper.cpp、Whisper 模型、Silero VAD、語音分離模型、ONNX Runtime 與主要 Python 套件版本；只讀取本機資訊，**不會下載或更新任何工具**

---

## 系統需求

| 項目 | 說明 |
|------|------|
| Python | 建議 3.10 以上 |
| 網路 | 啟動時查詢 yt-dlp 版本；下載影音、工具與模型時需連線 |

### 各平台支援情況

| 功能 | Windows | Linux | macOS |
|------|:-------:|:-----:|:-----:|
| 自動下載 yt-dlp | ✅ x64 | ✅ x64 | ✅（arm64 / x86_64） |
| 自動下載 FFmpeg | ✅ x64 | ✅ x64（靜態建置） | ✅（arm64 / x86_64） |
| 字幕轉錄（Whisper.cpp 自動安裝） | ✅ x64（Vulkan / CPU） | ✅ x64（Vulkan / CPU） | 使用隨程式封裝的 CPU 版 |
| 剪輯 GPU 編碼 | ✅ NVIDIA / Intel / AMD | 僅 NVIDIA（FFmpeg 需含 NVENC） | ❌ 僅 CPU |
| 語音分離 GPU 加速 | ✅ DirectML | ❌ 使用 CPU | ❌ 使用 CPU |

> macOS 從原始碼執行時，不會自動安裝 Whisper.cpp，請自行提供 `whisper-cli`（見下方「環境變數」）。
>
> **Linux 的 FFmpeg**：自動安裝已支援 johnvansickle 靜態建置中位於最上層資料夾的執行檔結構（已用模擬壓縮檔驗證）。若下載失敗，也可自行把 `ffmpeg` 與 `ffprobe` 放到 `bin/ffmpeg/`（即 `bin/ffmpeg/ffmpeg`）。

### 影片編碼需求（剪輯影片）

「剪輯影片」分頁一律重新編碼，所選的**編碼器**與**處理設備**必須同時被你的硬體與 FFmpeg 支援。

| 編碼器 | CPU | NVIDIA（NVENC） | Intel（QSV） | AMD（AMF） |
|--------|-----|-----------------|--------------|------------|
| H.264 | libx264 | 具 NVENC 的顯卡 | 具 Quick Sync 的 Intel 內顯／Arc | RX 5000 系列以上 |
| H.265 (HEVC) | libx265 | GTX 900 系列（Maxwell 第二代）以上 | 第 6 代 Core（Skylake）以上、Arc | RX 5000 系列以上 |
| **AV1** | libaom-av1（缺少時改用 libsvtav1） | **RTX 40 系列（Ada）以上**，含 RTX 50 系列 | Arc A／B 系列、Core Ultra（Meteor Lake 起） | **RX 7000 系列（RDNA 3）以上**，含 RX 9000 系列；Ryzen 8000 系列內顯 |

> **AV1 硬體編碼門檻**：NVIDIA RTX 40 以上、AMD RX 7000 以上、Intel Arc 或 Core Ultra 以上。不符合時請改用 CPU，或選擇 H.264 / H.265。
> AMD RX 6300 / 6400 / 6500 系列僅能解碼，沒有硬體編碼功能；AV1 軟體編碼（CPU）耗時較長。

使用上的注意事項：

- **驅動程式**：請安裝最新的顯示卡驅動。NVIDIA 驅動過舊時，可能無法使用與 FFmpeg 對應的 NVENC。
- **FFmpeg 發行包**：程式只確認 FFmpeg 是否內含所需編碼器，並不會預先檢測硬體。硬體不支援時，剪輯會失敗並顯示錯誤。可用 `ffmpeg -encoders` 查看是否有 `nvenc`、`qsv`、`amf` 字樣。
- **不會自動退回 CPU**：所選設備不支援時，程式會直接停止並提示，請手動選擇其他 GPU 或 CPU。
- **處理設備清單**：Windows 會列出所有顯卡（以 PowerShell 偵測，NVIDIA 另以 `nvidia-smi` 取得編號）；Linux / macOS 只偵測 NVIDIA（需要 `nvidia-smi`）與 CPU，Intel／AMD 顯卡不會出現在「剪輯影片」的設備清單中。
- **Linux**：靜態建置的 FFmpeg 不一定內含硬體編碼器；若沒有，請使用 CPU，或將支援硬體編碼的 FFmpeg 放入 `bin/ffmpeg/`。
- **macOS**：目前僅支援 CPU 編碼，沒有對應 VideoToolbox 的硬體編碼。
- **輸出規格**：影片為 8-bit 4:2:0（`yuv420p` / `nv12`），音訊重新編碼為 AAC。10-bit 或 HDR 來源會轉成 8-bit，且只會輸出第一條影片軌。
- **「跟來源一致」**：會依來源影片的編碼重新編碼，支援 H.264、H.265、AV1、VP9、VP8、MPEG-4、MPEG-2。
  - VP9：CPU（libvpx-vp9）或 Intel（vp9_qsv）
  - MPEG-2：CPU 或 Intel（mpeg2_qsv）
  - VP8、MPEG-4：僅 CPU
  - VP8 無法放入 MP4，輸出會自動改為 MKV
  - 其他編碼（例如 ProRes）不支援，請手動選擇 H.264、H.265 或 AV1
  - 選了 NVIDIA 或 AMD 顯卡處理上述僅限 CPU／Intel 的編碼時，會顯示不支援的警告

---

## 安裝與執行

### 1. 取得原始碼並建立虛擬環境

```bash
cd 剪輯工具箱
python -m venv .venv

# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate
```

### 2. 安裝相依套件

```bash
# PyQt5 請固定 5.15.11；5.15.12 有記憶體錯誤，會在啟動時當機
pip install PyQt5==5.15.11 requests numpy opencc-python-reimplemented
```

若專案內附有 `requirements.txt`，也可改用 `pip install -r requirements.txt`。

ONNX Runtime 請依平台擇一安裝，**不要同時安裝多個發行版本**，以免互相覆蓋：

```bash
# Windows x64（支援 DirectML GPU 加速）
pip install onnxruntime-directml

# Linux / macOS
pip install onnxruntime
```

### 3. 啟動

```bash
python main.py
```

每次啟動時，程式先透過 GitHub API 查詢 yt-dlp 的最新穩定版本，API 失敗時改由官方 Release 頁面的重新導向取得版本號。尚未安裝或版本過舊時，自動下載到暫存資料夾，驗證 SHA-256 並確認執行檔版本後才安裝或更新到 `bin/`。本機版本較新（例如 nightly）時不會降級；離線或更新失敗時保留原本已安裝的版本。若首次安裝且兩個查詢端點都不可用，需等網路恢復後重啟。FFmpeg 缺少時也會自動下載。Whisper.cpp 執行檔與各模型則在第一次使用對應功能時才下載。

> 這些檢查與下載都在主視窗顯示之前完成，網路不穩時啟動可能需要等待較久。

---

## 專案結構

```text
剪輯工具箱/
├── main.py                  # 主程式與 PyQt5 介面
├── LICENSE                  # GNU GPL v3.0 授權全文
├── README.md
├── assets/
│   └── tool.png             # 應用程式圖示
├── src/
│   └── services/
│       ├── installer.py     # 下載與驗證 yt-dlp / FFmpeg
│       ├── downloader.py    # 影片下載服務（呼叫 yt-dlp 執行檔）
│       ├── editor.py        # 影片剪輯與編碼（FFmpeg）
│       ├── subtitle.py      # 字幕轉錄（Whisper.cpp、VAD、OpenCC）
│       ├── separator.py     # 語音／背景分離（ONNX Runtime）
│       ├── settings.py      # 設定頁的本機元件版本查詢
│       └── self_test.py     # 發布前自我檢查
├── bin/                     # 執行時自動建立：工具與模型
│   ├── yt-dlp(.exe)
│   ├── ffmpeg/
│   ├── whisper.cpp/
│   └── models/
│       ├── whisper.cpp/     # Whisper 模型與 Silero VAD
│       └── voice-isolator/  # 語音分離模型
└── output/                  # 執行時自動建立：輸出檔案
    ├── downloads/
    ├── clips/
    ├── subtitle/
    └── separation/
```

`bin/` 與 `output/` 位於程式所在資料夾：從原始碼執行時是 `main.py` 旁；PyInstaller 打包後是執行檔旁（而非暫存的解壓目錄）。

---

## 外部下載來源與驗證

| 項目 | 來源 | 驗證 |
|------|------|------|
| yt-dlp | GitHub Releases（啟動時查詢最新穩定版） | 官方 SHA-256 清單、執行檔版本檢查；未驗證 GPG 簽章 |
| FFmpeg（Windows） | gyan.dev `ffmpeg-release-essentials.zip` | — |
| FFmpeg（macOS arm64） | eugeneware/ffmpeg-static `b6.1.1` | SHA-256 |
| FFmpeg（macOS x86_64） | jyn514/ffmpeg-static `5.1.2` | — |
| FFmpeg（Linux） | johnvansickle.com 靜態建置 | — |
| Whisper.cpp 執行檔 | [lemonade-sdk/whisper.cpp-rocm](https://github.com/lemonade-sdk/whisper.cpp-rocm) `v1.8.4`（Windows / Linux x64） | GitHub Release SHA-256；缺少時不自動安裝 |
| Whisper 模型 | Hugging Face `ggerganov/whisper.cpp` | SHA-1 |
| Silero VAD | Hugging Face `ggml-org/silero-v5.1.2` | SHA-256 |
| 語音分離模型 | Hugging Face `moonbox-dev/voice-isolator-ONNX`（固定 revision） | SHA-256 |

---

## 環境變數

若想使用自備的 Whisper.cpp 執行檔，可指定 `whisper-cli` 路徑：

| 變數 | 說明 |
|------|------|
| `WHISPER_CPP_EXECUTABLE` | 所有後端共用的 `whisper-cli` |
| `WHISPER_CPP_CPU_EXECUTABLE` | 僅 CPU 後端使用 |
| `WHISPER_CPP_VULKAN_EXECUTABLE` | 僅 Vulkan 後端使用 |

也可以直接把執行檔放在 `bin/whisper.cpp/<cpu 或 vulkan>/`，程式會優先使用。

---

## 自我檢查

發布前可用同一個入口檢查原始碼或打包後的執行檔：

```bash
python main.py --self-test report.txt
```

檢查內容包含：ONNX Runtime（CPU 實際推論；Windows x64 另檢查 DirectML）、OpenCC 簡轉繁、五種字幕格式輸出、主視窗與所有分頁、圖示、時間軸操作、設定儲存與還原，以及 FFmpeg 實際剪輯（含中文路徑）。測試需要 FFmpeg，請先安裝到 `PATH` 或放在 `bin/ffmpeg/`。

測試會略過啟動時的工具安裝／更新流程，也不會連網。結果會寫入指定的報告檔，全部通過時會出現 `SELF_TEST_OK` 並以代碼 `0` 結束。

---

## 常見問題

**GPU 無法使用或執行失敗？**
程式不會自動切換設備。請在「處理設備」手動改選其他 GPU 或 CPU。字幕轉錄使用 Vulkan 的 GPU 清單，語音分離使用 DirectML（DXGI）的 GPU 清單，兩者的編號與名稱可能不同。

**字幕漏字？**
取消勾選「啟用 VAD 語音偵測」後重試；VAD 可能略過極輕微或很短的語音。

**語音分離顯存不足？**
將「處理分段」改為 4 秒，或改用 CPU。

**Windows 上語音分離無法載入 ONNX Runtime？**
確認只安裝了 `onnxruntime-directml`，並已安裝 Microsoft Visual C++ 可轉散布套件。

**啟動時視窗較晚才出現？**
啟動時會偵測顯卡、查詢 yt-dlp 最新版本，必要時還要下載工具，全部完成後才會顯示主視窗；首次啟動或網路不穩時會比較久。

---

## 授權與致謝

### 本專案授權

本專案以 **GNU General Public License version 3.0（GPL-3.0-only）** 授權，授權全文請參閱 [LICENSE](LICENSE) 或 [GNU GPL v3.0 官方文本](https://www.gnu.org/licenses/gpl-3.0.html)。

你可以依 GPL v3.0 條款使用（包含商業用途）、研究、修改及重新散佈本專案。散佈原始碼或修改版本時，須保留適用的著作權與授權聲明，並依 GPL v3.0 提供相應原始碼；散佈可執行檔亦須依 GPL v3.0 第 6 條提供或使取得對應原始碼的合法方式，包括所需的建置與安裝控制腳本。程式依授權條款提供，不附任何保證。

### 第三方元件

本專案的 GPL v3.0 授權不會取代第三方元件、圖示、模型、執行檔或函式庫各自的授權。若將它們一併散佈，須另外遵守其授權、聲明與原始碼提供義務。

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [FFmpeg](https://ffmpeg.org/)（授權依發行版本而定，LGPL / GPL）
- [whisper.cpp](https://github.com/ggml-org/whisper.cpp)（MIT）與 Lemonade SDK 提供的 v1.8.4 建置
- OpenAI Whisper 模型、Silero VAD
- Inworld Voice Isolator（Copyright 2026 Inworld AI，Apache-2.0）；ONNX 轉換由 [moonbox-dev/voice-isolator-ONNX](https://huggingface.co/moonbox-dev/voice-isolator-ONNX) 提供（Apache-2.0）
- [OpenCC](https://github.com/BYVoid/OpenCC)（python 版：opencc-python-reimplemented）
- [Tabler Icons](https://github.com/tabler/tabler-icons) 的 Tool 圖示（MIT，Copyright © 2020-2026 Paweł Kuna）
- [PyQt5](https://www.riverbankcomputing.com/software/pyqt/)（GPL v3 / 商業授權，散佈時請留意）

請僅下載與處理你擁有權利或已獲授權使用的內容，並遵守各平台的服務條款。