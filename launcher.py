"""Windows ARM64 PyInstaller 入口：無主控台的自我測試也能保存啟動錯誤。"""
import os
import sys


def configure_platform_plugins():
    """Use the private directory populated explicitly by the ARM64 build."""
    if not getattr(sys, "frozen", False):
        return None
    from pathlib import Path

    folder = Path(sys._MEIPASS).resolve() / "qt-plugins" / "platforms"
    for name in ("qwindows.dll", "qoffscreen.dll"):
        if not (folder / name).is_file():
            raise RuntimeError(f"Missing bundled Qt platform plugin: {folder / name}")
    # This path is specific to QPA, leaving PyInstaller's other plugin paths
    # (image formats, styles, etc.) intact.
    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(folder)
    return folder


def register_platform_plugins(folder):
    # Also pass the Unicode path to Qt directly, independently of the native
    # environment encoding (the release test uses a Chinese extraction path).
    from PyQt5.QtCore import QCoreApplication

    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(folder)

    # The log showed QLibraryInfo turning Chinese directory names into '?'.
    # Register real Unicode paths for both the explicit QPA plugins and the
    # remaining packaged Qt plugins (image formats, styles, etc.).
    root = folder.parent.parent
    candidates = (folder.parent,
                  root / "PyQt5" / "Qt5" / "plugins",
                  root / "PyQt5" / "Qt" / "plugins",
                  root / "PyQt5" / "plugins")
    QCoreApplication.setLibraryPaths([str(path) for path in candidates if path.is_dir()])


def check_qt_plugins(folder, log):
    """Detect DLL load failures before QApplication can open a modal error."""
    from PyQt5.QtCore import QCoreApplication, QLibraryInfo, QPluginLoader, qInstallMessageHandler

    def qt_message(kind, context, message):
        print(f"Qt [{kind}] {message}", file=log, flush=True)
        # Qt 5 may display a native message box before its fatal error when QPA
        # cannot initialize. In CI, fail instead of waiting for someone to click.
        # The test explicitly requests exactly one backend (offscreen).
        if ("Could not load the Qt platform plugin \"offscreen\"" in message
                or "Could not find the Qt platform plugin \"offscreen\"" in message):
            print("FAIL: Qt offscreen platform initialization", file=log, flush=True)
            os._exit(1)

    qInstallMessageHandler(qt_message)
    print(f"Qt plugin path: {folder}; QLibraryInfo: "
          f"{QLibraryInfo.location(QLibraryInfo.PluginsPath)}", file=log, flush=True)
    print(f"Qt Unicode library paths: {QCoreApplication.libraryPaths()}",
          file=log, flush=True)
    loaders = []
    for name, key in (("qwindows.dll", "windows"), ("qoffscreen.dll", "offscreen")):
        path = folder / name
        loader = QPluginLoader(str(path))
        if not loader.load():
            raise RuntimeError(f"Qt cannot load {path}: {loader.errorString()}")
        # QPluginLoader::metaData() exists in C++ Qt but is not exposed by
        # this PyQt5 binding. The CI already verified these two named binaries
        # against the native wheel; load() is the actual runtime check.
        print(f"PASS: Qt platform DLL loaded: {path} ({key})", file=log, flush=True)
        loaders.append(loader)
    # Keep both loader objects and callback alive until the self-test finishes.
    return loaders, qt_message


def launch():
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        import faulthandler
        import traceback
        from pathlib import Path

        report = Path(sys.argv[2]).resolve()
        report.parent.mkdir(parents=True, exist_ok=True)
        startup = report.with_suffix(".startup.log")
        with startup.open("w", encoding="utf-8", buffering=1) as log:
            old_stdout, old_stderr = sys.stdout, sys.stderr
            old_stdin = sys.stdin
            with open(os.devnull, "r", encoding="utf-8") as null_input:
                sys.stdout = sys.stderr = log
                if sys.stdin is None:
                    sys.stdin = null_input
                faulthandler.enable(file=log)
                faulthandler.dump_traceback_later(120, repeat=True, file=log)
                try:
                    print("START: frozen application entry", flush=True)
                    folder = configure_platform_plugins()
                    if folder is not None:
                        os.environ["QT_DEBUG_PLUGINS"] = "1"
                        os.environ["QT_QPA_PLATFORM"] = "offscreen"
                    print("START: importing main", flush=True)
                    import main
                    print("PASS: main imported", flush=True)
                    if folder is not None:
                        from PyQt5.QtCore import qInstallMessageHandler
                        try:
                            register_platform_plugins(folder)
                            qt_loaders, qt_handler = check_qt_plugins(folder, log)
                            print("START: entering self-test", flush=True)
                            main.main()
                        finally:
                            qInstallMessageHandler(None)
                    else:
                        main.main()
                except SystemExit:
                    raise
                except BaseException:
                    traceback.print_exc(file=log)
                    return 1
                finally:
                    faulthandler.cancel_dump_traceback_later()
                    faulthandler.disable()
                    sys.stdout, sys.stderr, sys.stdin = old_stdout, old_stderr, old_stdin
        return 0

    # 一般桌面使用仍保持無主控台；原生套件可安全呼叫 flush() 等方法。
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    if sys.stdin is None:
        sys.stdin = open(os.devnull, "r", encoding="utf-8")
    folder = configure_platform_plugins()
    import main
    if folder is not None:
        register_platform_plugins(folder)
    main.main()
    return 0


if __name__ == "__main__":
    sys.exit(launch())
