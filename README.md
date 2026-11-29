# 🎬 剪輯工具箱 - Video Downloader & Editor

一個結合 YouTube 下載與影片剪輯的跨平台 GUI 工具

## 📋 功能介紹

- 📥 **影片下載**：使用 yt-dlp 下載 YouTube 影片
- ✂️ **影片剪輯**：使用 FFmpeg 剪輯與轉檔影片
- 🌍 **跨平台**：支援 Windows 與 Mac 系統

## 🚀 安裝方式

### Windows
1. 直接下載 `.exe` 安裝檔
2. 安裝完成後，首次啟動會自動下載 yt-dlp 與 FFmpeg

### Mac
1. 下載 `.dmg` 安裝檔
2. 拖曳至應用程式資料夾
3. 首次啟動會自動下載 yt-dlp 與 FFmpeg

## 🛠️ 開發環境

### 執行除錯
```bash
# 安裝依賴
pip install -r requirements.txt

# 執行除錯
python main.py
```

### 打包說明

#### 方法 1：使用 PyInstaller (建議)

```bash
# 打包成 .exe 檔案
pyinstaller --onefile --windowed main.py

# 生成檔案位置: dist/main.exe
```

常用參數：
- `--onefile`：單一執行檔
- `--windowed`：無控制台模式 (適用 GUI 應用)
- `--icon=app.ico`：設定圖標

#### 方法 2：使用 spec 檔案

建立 `build.spec`：
```python
# build.spec
block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=[],
    hiddenimports=['src.services.installer'],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    A*N(a.binaries, a.zipfiles, a.datas, cipher=block_cipher),
    name='剪輯工具箱',
    debug=False,
    bootloader_ignore_signals=False,
    cache_path=True,
    noarchive=False,
    window=True,
)
```

執行打包：
```bash
pyinstaller build.spec
```

#### 方法 3：Windows Installer 

使用 `pyinstaller --onefile --windowed main.py` 後，會生成 `dist/main.exe`。
搭配 [NSIS](https://nsis.sourceforge.io/) 可製作安裝程式。

## 📦 專案結構

```
剪輯工具箱/
├── main.py                           # 主程式入口
├── requirements.txt                  # Python 依賴
├── bin/                              # 工具下載目錄 (執行時自動下載)
│   ├── yt-dlp.exe                    # yt-dlp 可執行檔
│   └── ffmpeg/                       # FFmpeg 目錄
│       └── bin/                      # FFmpeg 可執行檔所在
├── src/
│   ├── __init__.py                   # 模組初始化
│   ├── tabs/
│   │   └── __init__.py               # 分頁模組
│   ├── services/
│   │   ├── __init__.py               # 服務模組
│   │   └── installer.py              # 下載與安裝工具 (首次啟動下載)
│   └── components/                   # GUI 組件
│       └── __init__.py               # 組件模組
└── README.md                         # 本說明文件
```

## ⏳ 開發進度

### ✅ 已完成
- [x] 專案目錄結構建立
- [x] README.md 設計文件
- [x] requirements.txt 依賴配置
- [x] ToolInstaller 下載模組 (yt-dlp & FFmpeg)
- [x] 主視窗框架與分頁結構

### 🚧 待完成
- [ ] 影片下載功能 (DownloadTab)
- [ ] 影片剪輯功能 (EditTab)
- [ ] 設定分頁
- [ ] 下載進度條與彈窗
- [ ] FFmpeg 剪輯服務
- [ ] 跨平台測試

## 🔧 使用說明

### 影片下載
1. 輸入 YouTube 影片網址
2. 選擇下載格式與畫質
3. 點擊「下載」即可

### 影片剪輯
1. 選擇來源影片
2. 設定縮寫條時間
3. 選擇輸出格式與品質
4. 點擊「開始剪輯」

## ⚖️ 授權

- yt-dlp: MIT License
- FFmpeg: LGPL v2.1
- 本專案: MIT

## 🧪 測試方法

### 1. 執行除錯測試
```bash
# 安裝依賴
pip install -r requirements.txt

# 執行主程式
python test_gui.py  # 測試 GUI
# 或
python main.py      # 執行主程式
```

### 2. 打包測試 (Windows)
```bash
# 安裝 PyInstaller
pip install pyinstaller

# 打包測試
pyinstaller --onefile --windowed main.py

# 查看產出
dir dist\
```

### 3. 跨平台測試
- **Windows**：使用以上方法
- **Mac**：安裝 Homebrew，或使用 `pyinstaller` 直接在 Mac 上打包

## 📝 下一步開發建議

1. 實作 `DownloadTab`：下載功能介面
2. 實作 `EditTab`：剪輯功能介面
3. 添加下載進度條與回饋
4. 添加設定頁面以設定下載路徑
5. 加入快捷鍵與檔案拖曳功能