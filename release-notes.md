## v1.1.0 更新內容

### ✨ 新功能：只下載音訊

在「📥 下載影片」勾選 **只下載音訊**，就能直接取得音訊檔，不必先下載影片再自己轉檔。

- 可用下拉選單選擇格式：**MP3（預設）**、M4A (AAC)、Opus、FLAC、WAV
- 以最高音質轉檔（MP3 為 VBR V0）；選 M4A 或 Opus 時，若網站本來就提供相同編碼的音軌，會直接取用、不重新編碼
- 縮圖、中繼資料與章節照常嵌入（WAV 格式不支援嵌入縮圖）
- 勾選後，畫質、避免 VP09、合併格式等只對影片有用的選項會自動停用

### ⚡ 效能改善：字幕轉錄可設定 CPU 執行緒數

先前字幕轉錄固定只用 4 個 CPU 執行緒，現在預設使用**全部執行緒**，也可以在「📝 字幕轉錄」手動調整。

- 以 8 核心 16 執行緒的 CPU 實測 6 分鐘語音，CPU 轉錄從約 175 秒縮短為約 116 秒（**約快 1/3**）
- 用 CPU 轉錄時效果最明顯，**macOS 與 Windows ARM64 版本**的字幕轉錄只使用 CPU，受益最多
- 轉錄時如果電腦變卡，可以把執行緒數調低

### ⬆️ 從 v1.0.0 更新

- 下載新版並解壓縮到新的資料夾即可，**設定會自動沿用**
- 想省下重新下載模型的時間（Whisper turbo 模型約 1.6 GB），可以把舊版資料夾中的 `bin/models` 資料夾複製到新版資料夾的 `bin` 裡
- 使用預設輸出位置時，舊版下載或輸出的檔案在舊版資料夾的 `output` 內，刪除舊版前請先搬出

### 📦 該下載哪個檔案？

| 電腦 | 檔案 |
|------|------|
| Windows（一般 Intel / AMD 處理器） | `VideoToolbox-Windows-x64.zip` |
| Windows（ARM 處理器，例如 Snapdragon） | `VideoToolbox-Windows-arm64.zip` |
| Mac（Apple M 系列晶片） | `VideoToolbox-macOS-arm64.tar.gz` |
| Mac（Intel 處理器） | `VideoToolbox-macOS-x64.tar.gz` |
| Linux | `VideoToolbox-Linux-x64.tar.gz` |

解壓縮後執行資料夾中的 `VideoToolbox` 即可。遇到問題歡迎到 [Issues](https://github.com/SoloClip/clip-toolbox/issues/new) 回報。
