"""VideoToolbox 的發布前自我檢查：可在原始碼與 PyInstaller 免安裝版中執行。"""
from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from unittest.mock import patch


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_onnx(root):
    # 使用正式套件隨附的小模型，不下載大型語音分離模型。
    from src.services.separator import _load_dependencies
    np, ort = _load_dependencies(root)
    providers = ort.get_available_providers()
    print(f"NumPy {np.__version__}; ONNX Runtime {ort.__version__}: {providers}")
    require("CPUExecutionProvider" in providers, "缺少 ONNX CPU provider")
    if sys.platform == "win32" and platform.machine().lower() in ("amd64", "x86_64"):
        require("DmlExecutionProvider" in providers, "Windows x64 缺少 DirectML provider")
    from onnxruntime.datasets import get_example
    model = Path(get_example("sigmoid.onnx"))
    require(model.is_file(), "ONNX Runtime 範例模型未封裝")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(model.read_bytes(), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    info = session.get_inputs()[0]
    shape = [x if isinstance(x, int) and x > 0 else 2 for x in info.shape]
    data = np.zeros(shape, dtype=np.float32)
    result = session.run(None, {info.name: data})[0]
    np.testing.assert_allclose(result, np.full(shape, 0.5, dtype=np.float32), atol=1e-6)
    print("PASS: ONNX CPU 實際推論（Windows 另驗證 DML provider 存在）")


def check_opencc():
    from src.services.subtitle import SubtitleGenerator
    convert = SubtitleGenerator._converter()
    require(convert("简体中文") == "簡體中文", "OpenCC 轉換失敗或資料檔缺失")
    print("PASS: OpenCC 簡轉繁")


def check_subtitles(root):
    from src.services.subtitle import SubtitleGenerator
    root.mkdir(parents=True, exist_ok=True)
    sample = {"transcription": [
        {"offsets": {"from": 1000, "to": 2500}, "text": "測試字幕"},
    ]}
    files = SubtitleGenerator._write_formats(
        sample, root, ("srt", "vtt", "txt", "tsv", "json"), None
    )
    require(len(files) == 5 and all(p.is_file() and p.stat().st_size for p in files),
            "字幕格式輸出不完整")
    require("00:00:01,000 --> 00:00:02,500" in (root / "subtitle.srt").read_text(encoding="utf-8"),
            "SRT 時間戳不正確")
    require((root / "subtitle.vtt").read_text(encoding="utf-8").startswith("WEBVTT"),
            "VTT 標頭不正確")
    require("測試字幕" in (root / "subtitle.txt").read_text(encoding="utf-8"), "字幕文字遺失")
    require(json.loads((root / "subtitle.json").read_text(encoding="utf-8")) == sample,
            "JSON 字幕不正確")
    print("PASS: 5 種字幕格式（使用合成字幕資料，非語音模型推論）")
    check_custom_vocabulary(root)


def check_custom_vocabulary(root):
    import struct
    from src.services.subtitle import (
        SubtitleGenerator, build_prompt, count_prompt_tokens, make_replacer,
        parse_prompt_words, parse_replacements,
    )
    require(parse_prompt_words(" 林霈岑 \n\n曜澄科技\n林霈岑\n") == ("林霈岑", "曜澄科技"),
            "提示詞解析錯誤（空白、空行、重複）")
    rules, errors = parse_replacements("境界 => 鏡界\n\n林佩岑 ＝＞ 林霈岑\n缺少箭頭\n => 沒有錯字\n嗯 =>\n")
    require(rules == (("境界", "鏡界"), ("林佩岑", "林霈岑"), ("嗯", "")) and errors == (4, 5),
            f"取代規則解析錯誤：{rules} {errors}")
    replace = make_replacer((("工具", "X"), ("工具箱", "Y"), ("A", "B"), ("B", "C")))
    require(replace("工具箱和工具 A") == "Y和X B", "取代規則沒有長詞優先或發生連鎖取代")
    require(make_replacer(()) is None, "沒有規則時不應建立取代函式")
    require(build_prompt(("陳翊綸", "曜澄"), "zh", lambda s: s.replace("陳", "陈")) == "以下内容会提到陈翊綸、曜澄。",
            "中文提示詞格式錯誤")
    require(build_prompt(("SoloClip", "OpenAI"), "en") == "SoloClip, OpenAI", "英文提示詞格式錯誤")
    require(build_prompt((), "zh") == "", "沒有提示詞時應為空字串")

    # 取代規則在繁體轉換之後套用到整段文字，各格式一致。
    sample = {"transcription": [{"offsets": {"from": 0, "to": 1000}, "text": "欢迎来到境界工作室",
                                 "tokens": [{"text": "境界"}]}]}
    SubtitleGenerator._write_formats(sample, root, ("srt", "txt", "json"),
                                     lambda s: s.replace("欢迎来到", "歡迎來到"),
                                     make_replacer((("境界", "鏡界"),)))
    require("歡迎來到鏡界工作室" in (root / "subtitle.srt").read_text(encoding="utf-8"), "SRT 未套用取代規則")
    require("歡迎來到鏡界工作室" in (root / "subtitle.txt").read_text(encoding="utf-8"), "TXT 未套用取代規則")
    saved = json.loads((root / "subtitle.json").read_text(encoding="utf-8"))
    require(saved["transcription"][0]["text"] == "歡迎來到鏡界工作室", "JSON 未套用取代規則")

    # 以最小 ggml 模型檔驗證詞表讀取與 whisper.cpp 相同的切詞＋最長比對（含略過未知位元組）。
    vocab = ["剪", "輯", "剪輯", ",", "Solo", " Clip"]
    model = root / "ggml-vocab-test.bin"
    with model.open("wb") as f:
        f.write(struct.pack("<I11i", 0x67676D6C, len(vocab), 1500, 384, 6, 4, 448, 384, 6, 4, 80, 1))
        f.write(struct.pack("<2i", 1, 1) + struct.pack("<f", 0.0) + struct.pack("<i", len(vocab)))
        for token in vocab:
            data = token.encode("utf-8")
            f.write(struct.pack("<I", len(data)) + data)
    require(count_prompt_tokens(model, "剪輯, Solo Clip") == (4, 223), "提示詞 token 數計算錯誤")
    print("PASS: 自訂詞彙（提示詞格式、取代規則、token 計算）")


def check_gui(module, root, app):
    from PyQt5.QtCore import QSettings, Qt
    from PyQt5.QtGui import QIcon
    from PyQt5.QtTest import QTest

    png = module.RESOURCE_ROOT / "assets" / "tool.png"
    require(png.is_file() and not QIcon(str(png)).pixmap(32, 32).isNull(),
            f"程式圖示未封裝或無法解碼：{png}")
    icon = module.load_application_icon()
    require(not icon.pixmap(32, 32).isNull(), "應用程式圖示無法顯示")
    app.setWindowIcon(icon)

    # 臨時資料與設定，禁止啟動時連網並保留實際平台設備偵測流程。
    root.mkdir(parents=True, exist_ok=True)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(root / "config"))
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(module, "APP_ROOT", root))
        stack.enter_context(patch.object(module, "BIN_DIR", root / "bin"))
        stack.enter_context(patch.object(module, "OUTPUT_DIR", root / "output"))
        stack.enter_context(patch.object(module.MainWindow, "initialize_tools", lambda self: None))

        def create():
            w = module.MainWindow()
            w.setWindowIcon(icon)
            w.show()
            app.processEvents()
            return w

        window = create()
        try:
            tabs = window.centralWidget()
            require(tabs.count() >= 6, f"分頁數量錯誤：{tabs.count()}")
            names = [tabs.tabText(i) for i in range(tabs.count())]
            for name in ("首頁", "下載影片", "剪輯影片", "字幕轉錄", "語音分離", "設定"):
                require(any(name in x for x in names), f"缺少分頁：{name}")
            require(not window.windowIcon().pixmap(32, 32).isNull(), "主視窗圖示無效")
            require(window.separation_format_combo.currentData() == "mp3", "語音分離預設不是 MP3")
            require(window.subtitle_language_combo.currentData() == "zh", "字幕預設不是中文")
            require(window.subtitle_format_combo.currentData() == "srt", "字幕預設不是 SRT")
            require(not window.cb_audio_only.isChecked(), "預設不應只下載音訊")
            require(window.audio_format_combo.currentData() == "mp3", "音訊下載預設不是 MP3")
            require(not window.audio_format_combo.isEnabled(), "未勾選只下載音訊時格式選單應停用")
            all_threads = max(1, os.cpu_count() or 1)
            require(window.subtitle_threads_spin.value() == all_threads, "字幕執行緒預設不是全部 CPU 執行緒")
            require(window.subtitle_threads_spin.maximum() == all_threads, "字幕執行緒上限不是 CPU 執行緒數")
            require(not window.subtitle_prompt_edit.toPlainText() and not window.subtitle_replace_edit.toPlainText(),
                    "自訂詞彙預設應為空白")
            require(window.cb_avoid_vp09.toolTip() == "部分剪輯軟體無法很好支援VP09影片",
                    "VP09 提示文字遺失")
            require(window.remember_settings_check.isChecked(), "預設未啟用記憶設定")
            # 鍵盤操作雙把手，避免 offscreen 環境必須擁有實際滑鼠。
            timeline = module.TimelineSlider()
            timeline.set_duration(10.0)
            QTest.keyClick(timeline, Qt.Key_Right)
            QTest.keyClick(timeline, Qt.Key_Down)
            QTest.keyClick(timeline, Qt.Key_Left)
            start, end = timeline.get_times()
            require(abs(start - 0.1) < 1e-6 and abs(end - 9.9) < 1e-6, "時間軸頭尾操作異常")
            timeline.close()

            index = window.subtitle_format_combo.findData("vtt")
            require(index >= 0, "缺少 WebVTT")
            window.subtitle_format_combo.setCurrentIndex(index)
            window.subtitle_threads_spin.setValue(1)
            window.subtitle_prompt_edit.setPlainText("林霈岑\n曜澄科技")
            window.subtitle_replace_edit.setPlainText("境界 => 鏡界")
            window._save_preferences()
            prefs = window._read_preferences()
            for field, folder in window._DEFAULT_OUTPUT_SUBDIRS.items():
                require(prefs[field] == f"output/{folder}", f"預設輸出路徑沒有以相對形式保存：{field}")
            # 自訂輸出即使碰巧符合標準資料夾結構，也不能被新版重新猜成預設。
            custom = root / "自訂輸出" / "VideoToolbox" / "output" / "clips"
            window.output_path_input.setText(str(custom))
            window._save_preferences()
            require(window._read_preferences()["output_path_input"] == str(custom),
                    "自訂輸出沒有保存絕對路徑")
        finally:
            window.close()
            app.processEvents()

        # 模擬免安裝版從原目錄搬移到新目錄，仍使用同一份使用者設定。
        moved = root / "新版 程式"
        with patch.object(module, "APP_ROOT", moved), \
                patch.object(module, "BIN_DIR", moved / "bin"), \
                patch.object(module, "OUTPUT_DIR", moved / "output"):
            reopened = create()
            try:
                require(reopened.subtitle_format_combo.currentData() == "vtt", "重開視窗未還原設定")
                require(reopened.subtitle_threads_spin.value() == 1, "重開視窗未還原字幕執行緒數")
                require(reopened.subtitle_prompt_edit.toPlainText() == "林霈岑\n曜澄科技"
                        and reopened.subtitle_replace_edit.toPlainText() == "境界 => 鏡界",
                        "重開視窗未還原自訂詞彙")
                for field, folder in reopened._DEFAULT_OUTPUT_SUBDIRS.items():
                    expected = custom if field == "output_path_input" else moved / "output" / folder
                    require(Path(getattr(reopened, field).text()) == expected,
                            f"搬移程式後輸出設定不正確：{field}")
                require(reopened.downloader.download_dir == moved / "output" / "downloads",
                        "下載服務仍指向舊路徑")
                require(reopened.subtitle.output_dir == moved / "output" / "subtitle",
                        "字幕服務仍指向舊路徑")
                require(reopened.separator.output_dir == moved / "output" / "separation",
                        "語音分離服務仍指向舊路徑")
                require(not custom.exists(), "還原設定時不應建立尚未使用的自訂目錄")
            finally:
                reopened.close()
                app.processEvents()

            # 模擬舊版只存絕對路徑：共同的舊程式 output 結構應遷移為預設。
            old_app = root / "舊版程式"
            legacy = {
                field: str(old_app / "output" / folder)
                for field, folder in module.MainWindow._DEFAULT_OUTPUT_SUBDIRS.items()
            }
            legacy_custom = root / "其他自訂位置" / "output" / "clips"
            legacy["output_path_input"] = str(legacy_custom)
            legacy["subtitle_format_combo"] = "vtt"
            settings = QSettings(QSettings.IniFormat, QSettings.UserScope, "VideoToolbox", "VideoToolbox")
            settings.setValue("remember_settings", True)
            settings.setValue("preferences", json.dumps(legacy, ensure_ascii=False))
            settings.sync()
            migrated = create()
            try:
                for field, folder in migrated._DEFAULT_OUTPUT_SUBDIRS.items():
                    expected = legacy_custom if field == "output_path_input" else moved / "output" / folder
                    require(Path(getattr(migrated, field).text()) == expected,
                            f"舊版輸出路徑遷移失敗：{field}")
                require(migrated.subtitle_format_combo.currentData() == "vtt", "遷移後其他設定遺失")
                migrated._save_preferences()
                prefs = migrated._read_preferences()
                require(prefs.get("_output_paths_version") == 2
                        and prefs["location_input"] == "output/downloads"
                        and prefs["output_path_input"] == str(legacy_custom),
                        "遷移後未使用新版輸出設定格式")
            finally:
                migrated.close()
                app.processEvents()
    print("PASS: 主視窗、所有分頁、圖示解碼、時間軸、設定保存與還原")
    print("PASS: 預設輸出跟隨程式搬移、自訂絕對路徑保留、舊版設定遷移")


def media_command(*args, timeout=60):
    result = subprocess.run([str(x) for x in args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    return result.stdout


def check_media(module, root, ffmpeg):
    from src.services.editor import VideoEditor, GPUNotSupportedError
    root.mkdir(parents=True, exist_ok=True)
    source = root / "測試 來源.mp4"
    target = root / "剪輯 結果.mp4"
    media_command(ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                  "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=25",
                  "-t", "2", "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", source)
    duration = module.get_video_duration(ffmpeg, source)
    require(abs(duration - 2.0) < 0.15, f"FFprobe 時長異常：{duration}")
    frame, _ = module.extract_video_thumbnail(ffmpeg, source, 0.7, duration)
    require(not module.preview_image_from_rgb(frame).isNull(), "影片縮圖無法解碼")

    editor = VideoEditor(Path(ffmpeg), root / "output")
    editor.set_source_file(source)
    editor.set_output_path(target)
    editor.set_device("cpu", "CPU")
    editor.set_encoder("source")
    editor.config.start_time = 0.3
    editor.config.end_time = 1.3
    # 明確驗證「跟來源一致」走重新編碼，而非 stream copy。
    cmd = editor._build_ffmpeg_cmd()
    require("-c:v" in cmd and cmd[cmd.index("-c:v") + 1] == "libx264", "來源編碼未重新編碼")
    messages = []
    editor.set_progress_callback(lambda *args: messages.append(args))
    require(editor.start_clip(), "剪輯無法啟動")
    editor._process_thread.join(45)
    if editor.is_processing():
        editor.stop_clip()
        editor._process_thread.join(10)
        raise RuntimeError("影片剪輯逾時")
    require(target.is_file() and target.stat().st_size > 0
            and any(x[0] == 100 for x in messages), f"影片剪輯失敗：{messages[-3:]}")
    require(abs(module.get_video_duration(ffmpeg, target) - 1.0) < 0.2, "剪輯長度異常")
    # 測試不支援的 GPU/codec 被拒絕；不需要實體顯卡。
    editor.set_device("discrete_gpu", "GPU: NVIDIA GeForce RTX 5070 Ti")
    try:
        editor._get_encoder_options("vp9")
    except GPUNotSupportedError:
        pass
    else:
        raise RuntimeError("不支援的 GPU 編碼沒有拒絕")
    print("PASS: FFmpeg、中文路徑、時長、實際縮圖、CPU 重新編碼、不支援 GPU 拒絕")


def check_macos_whisper(module, root, ffmpeg):
    """在 macOS / Windows ARM64 打包程式內實測原生 whisper-cli；CI 提供已驗證的測試模型。"""
    from src.services.subtitle import SubtitleConfig, SubtitleGenerator

    bundle = Path(getattr(sys, "_MEIPASS", module.RESOURCE_ROOT))
    expected = bundle / "bin" / "whisper.cpp" / "cpu" / ("whisper-cli.exe" if os.name == "nt" else "whisper-cli")
    require(expected.is_file() and os.access(expected, os.X_OK), "缺少 封裝的原生 Whisper.cpp")
    require((expected.parent / "licenses" / "LICENSE-whisper.cpp.txt").is_file(),
            "Whisper.cpp MIT 授權未封裝")
    root.mkdir(parents=True, exist_ok=True)
    service = SubtitleGenerator(root / "output", root)
    # 即使 runner 有自備 CLI，也必須使用剛打包的版本。
    with patch.dict(os.environ):
        for key in ("WHISPER_CPP_CPU_EXECUTABLE", "WHISPER_CPP_EXECUTABLE"):
            os.environ.pop(key, None)
        require(service._binary("cpu") == expected.resolve(), "未選取隨程式封裝的 CLI")
        print("START: bundled Whisper.cpp --help", flush=True)
        media_command(expected, "--help")
        fixtures = os.environ.get("VIDEOTOOLBOX_MAC_WHISPER_FIXTURES")
        if not fixtures:
            print("PASS: 封裝的原生 Whisper.cpp 可啟動；未提供模型測試資料，略過語音推論")
            return
        fixtures = Path(fixtures)
        service.model_dir.mkdir(parents=True, exist_ok=True)
        for name in ("ggml-tiny.bin", "ggml-silero-v5.1.2.bin"):
            require((fixtures / name).is_file(), f"缺少 CI 模型測試資料：{name}")
            shutil.copyfile(fixtures / name, service.model_dir / name)
        audio = root / "字幕測試.wav"
        shutil.copyfile(fixtures / "audio.wav", audio)
        events = []

        def record_progress(progress, message, state):
            events.append((progress, message, state))
            print(f"Whisper [{state}] {progress}%: {message}", flush=True)

        service.set_progress_callback(record_progress)
        config = SubtitleConfig(source=str(audio), language="en", model="tiny",
                                output_format="all", traditional=False, vendor="cpu", vad=True)
        # 直接走應用程式真實轉錄流程：FFmpeg、模型雜湊、VAD、Whisper、字幕輸出。
        service._run(config, ffmpeg)
        require(events and events[-1][2] == "完成", f"原生 Whisper 轉錄失敗：{events[-3:]}")
        srt = service.output_dir / "字幕測試.srt"
        require(srt.is_file() and "-->" in srt.read_text(encoding="utf-8"),
                "原生 Whisper.cpp 未產生含時間戳的字幕")
        require(all((service.output_dir / f"字幕測試.{ext}").is_file()
                    for ext in ("srt", "vtt", "txt", "tsv", "json")), "Whisper 輸出不完整")
    print("PASS: 封裝版 Whisper.cpp CPU 真實語音轉錄、VAD 與字幕輸出")


def run(module, args):
    """回傳 0 表示全部通過；測試失敗必須回傳非零。"""
    if len(args) != 1:
        print("Usage: VideoToolbox --self-test REPORT_PATH", file=sys.stderr)
        return 2
    report = Path(args[0]).resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    # Windows --windowed 沒有控制台，所以使用獨立報告。
    with report.open("w", encoding="utf-8", buffering=1) as log:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            try:
                os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
                print("START: QApplication", flush=True)
                from PyQt5.QtWidgets import QApplication
                app = QApplication(["VideoToolbox self-test"])
                app.setQuitOnLastWindowClosed(False)
                print(f"{platform.platform()} | {platform.machine()} | Python {sys.version}")
                print(f"Frozen={getattr(sys, 'frozen', False)}; Qt platform={app.platformName()}")
                ffmpeg = shutil.which("ffmpeg")
                if not ffmpeg:
                    candidate = module.BIN_DIR / "ffmpeg" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
                    ffmpeg = str(candidate) if candidate.is_file() else None
                require(ffmpeg, "測試需要 FFmpeg：請安裝到 PATH 或專案 bin/ffmpeg")
                with tempfile.TemporaryDirectory(prefix="VideoToolbox 測試 ") as tmp:
                    root = Path(tmp)
                    print("START: ONNX Runtime", flush=True)
                    check_onnx(root)
                    print("START: OpenCC", flush=True)
                    check_opencc()
                    print("START: subtitle formats", flush=True)
                    check_subtitles(root / "字幕")
                    print("START: GUI and preferences", flush=True)
                    check_gui(module, root / "介面", app)
                    print("START: FFmpeg and media editing", flush=True)
                    check_media(module, root / "媒體", ffmpeg)
                    if (sys.platform == "darwin" or (os.name == "nt" and platform.machine().lower() in ("arm64", "aarch64"))) and getattr(sys, "frozen", False):
                        print("START: bundled Whisper.cpp inference and VAD", flush=True)
                        check_macos_whisper(module, root / "Whisper", ffmpeg)
                print("SELF_TEST_OK")
                return 0
            except Exception:
                traceback.print_exc()
                return 1
