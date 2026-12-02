# VideoToolbox — 五平台原生免安裝版建置更新

將 ZIP 內的檔案按原有相對路徑覆蓋或合併到專案根目錄（包含隱藏的 .github）。這是更新包，並非完整專案；其餘現有檔案、圖示、授權文件均繼續保留。

## 建置矩陣

| 平台 | GitHub runner | Python | 語音分離 |
|---|---|---|---|
| Windows x64 | windows-latest | 3.14.3 | ONNX Runtime DirectML 1.24.4 |
| Windows ARM64 | windows-11-vs2026-arm | 3.14.3 | ONNX Runtime CPU |
| Linux x64 | ubuntu-24.04 | 3.14.3 | ONNX Runtime CPU |
| macOS ARM64 | macos-15 | 3.14.3 | ONNX Runtime CPU |
| macOS Intel x64 | macos-15-intel | 3.13 | ONNX Runtime 1.23.2 CPU |

Python 3.13 是 Intel Mac 的專屬設定，因 ONNX Runtime 1.23.2 提供 Intel Mac Python 3.13 wheel，新版 1.24.4 沒有對應 Intel Mac wheel。Windows ARM64 使用社群維護的 PyQt5-WinARM64 / PyQt5-sip-WinARM64（不是 Riverbank 官方 Windows ARM64 wheel），已固定版本。正式發行前，請檢查該第三方 wheel 的來源與授權；相關程式碼與建置來源參考 https://github.com/ViciousSquid/PyQt5-WinARM64 和 https://pypi.org/project/PyQt5-WinARM64/ 。

Windows ARM64 使用官方 yt-dlp ARM64 執行檔、FFmpeg-Builds 的 ARM64 靜態建置、原生 CPU Whisper.cpp，後者使用 v1.9.6（較新版本才加入 MSVC ARM64 建置支援）；macOS 雙架構則沿用 v1.8.4。Windows x64 的 GPU 字幕、DirectML 與其他既有平台功能照舊。ARM64 的硬體編碼支援取決於實際 FFmpeg 及裝置驅動，不保證 Qualcomm NPU / GPU 加速。

## 檔案

- .github/workflows/build.yml：以本次提供的 workflow 為基準，加入兩個架構、原生檢查、Release 五個資產確認。
- requirements.txt：依上一次提供的 requirements.txt，分架構安裝依賴。
- ci/build_macos_whisper.sh：沿用已知的腳本，改為原生 Intel 或 Apple Silicon 建置。
- ci/build_windows_arm_whisper.ps1：新增 Windows ARM64 Whisper.cpp CPU 建置、模型校驗。
- ci/check_macos_tools.py：保留原路徑，擴充原生 Windows ARM64 與 macOS 雙架構首次啟動測試。
- main.py、src/services/{installer,subtitle,self_test}.py：由之前交付的最新版修正包整理，僅調整架構相關行為。
  若你在上次交付後又編輯過同名檔案，請先比較並合併差異，以免覆蓋後續修改。

## 測試與發布

先 commit / push 到 main，進入 Actions 檢查五個 Build job。所有工作成功後，再建立新的 v* tag，Release 才會自動發布五份壓縮檔。若任一平台有錯誤，Release 不會發布。

本更新在 Linux 工作區通過 Python 語法編譯、Bash 語法、YAML 矩陣與依賴標記檢查；並未在 GitHub runner 真正執行 Windows ARM64 / macOS Intel 打包。新增平台仍需跑完整 Actions 驗收，尤其 Windows ARM64 的社群 Qt 套件及原生編譯相容性、Intel Mac 較舊 ONNX Runtime 對實際語音分離模型的相容性。
