"""Check/locate the exact Qt platform binaries shipped by the native ARM64 wheel."""
from __future__ import annotations

import argparse
import hashlib
import struct
from pathlib import Path

PLUGINS = ("qwindows.dll", "qoffscreen.dll")


def pe_machine(path: Path) -> int:
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise RuntimeError(f"Not PE: {path}")
        f.seek(0x3C)
        offset = struct.unpack("<I", f.read(4))[0]
        f.seek(offset)
        if f.read(4) != b"PE\0\0":
            raise RuntimeError(f"Invalid PE: {path}")
        return struct.unpack("<H", f.read(2))[0]


def verify_native(path: Path) -> None:
    if not path.is_file():
        raise RuntimeError(f"Missing Qt platform plugin: {path}")
    machine = pe_machine(path)
    if machine != 0xAA64:
        raise RuntimeError(f"Expected ARM64 (0xAA64), got 0x{machine:04X}: {path}")


def source_platforms() -> Path:
    import PyQt5

    # The WinARM64 wheel bundles Qt5 here. Do not use PATH, a system Qt
    # installation or the distribution metadata of the differently named wheel.
    folder = Path(PyQt5.__file__).resolve().parent / "Qt5" / "plugins" / "platforms"
    for name in PLUGINS:
        verify_native(folder / name)
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source-dir", action="store_true")
    mode.add_argument("--package", type=Path)
    args = parser.parse_args()
    source = source_platforms()
    if args.source_dir:
        print(source.as_posix())
        return
    target = args.package.resolve() / "qt-plugins" / "platforms"
    for name in PLUGINS:
        original, bundled = source / name, target / name
        verify_native(bundled)
        if hashlib.sha256(original.read_bytes()).digest() != hashlib.sha256(bundled.read_bytes()).digest():
            raise RuntimeError(f"Bundled Qt plugin differs from its wheel: {bundled}")
        print(f"PASS: native ARM64 Qt plugin {bundled}")


if __name__ == "__main__":
    main()
