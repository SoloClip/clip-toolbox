"""Windows ARM64 PyInstaller 入口：無主控台的自我測試也能保存啟動錯誤。"""
import os
import sys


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
                    print("START: frozen application entry; importing main", flush=True)
                    import main
                    print("PASS: main imported; entering self-test", flush=True)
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
    import main
    main.main()
    return 0


if __name__ == "__main__":
    sys.exit(launch())
