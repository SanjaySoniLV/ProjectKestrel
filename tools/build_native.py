"""Build the native RAW develop library that kestrel_analyzer/raw_develop.py loads.

    python tools/build_native.py [--required]

Writes analyzer/kestrel_analyzer/native/<library>, which the PyInstaller specs bundle
with the rest of kestrel_analyzer/. Needs a C++ compiler: clang-cl from LLVM plus the
Visual Studio C++ build tools on Windows, clang++ or g++ elsewhere. Kestrel runs
without the library, only slower, so a failed build is an error only with --required.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "analyzer" / "native"
OUTPUT = ROOT / "analyzer" / "kestrel_analyzer" / "native"
sys.path.insert(0, str(ROOT / "analyzer"))

from kestrel_analyzer.raw_develop import LIBRARY_NAME  # noqa: E402


def find_compiler() -> str | None:
    if sys.platform == "win32":
        llvm = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LLVM" / "bin" / "clang-cl.exe"
        return shutil.which("clang-cl") or (str(llvm) if llvm.is_file() else None)
    return shutil.which("clang++") or shutil.which("g++")


def build(compiler: str) -> Path:
    windows = sys.platform == "win32"
    x86 = platform.machine().lower() in ("amd64", "x86_64")
    if windows:
        # /MT links the C++ runtime in, so the DLL has no redistributable to miss.
        flags = ["/nologo", "/c", "/O2", "/MT", "/EHsc", "/std:c++17", "/clang:-O3", "/clang:-ffp-contract=off"]
        # Microsoft's headers reject any clang older than the newest one, although this code
        # needs nothing recent. A real incompatibility would still fail to compile.
        flags.append("/D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH")
        avx2, define, name_object = ["/arch:AVX2"], "/D", lambda p: [f"/Fo{p}"]
    else:
        flags = ["-c", "-O3", "-std=c++17", "-fPIC", "-fvisibility=hidden", "-ffp-contract=off"]
        if sys.platform == "darwin":
            flags.append("-mmacosx-version-min=14.0")
        avx2, define, name_object = ["-mavx2"], "-D", lambda p: ["-o", str(p)]
    have_avx2 = [f"{define}KESTREL_HAVE_AVX2"] if x86 else []
    # LibRaw's arm64 builds fuse multiply-adds, its x86 builds do not. The kernel follows it on
    # each; the rest of the library never fuses, because it has to match NumPy.
    kernel_rounding = [] if x86 else ["/clang:-ffp-contract=on" if windows else "-ffp-contract=on"]
    units = [
        ("raw_develop.cpp", "raw_develop", have_avx2),
        ("develop_kernel.cpp", "kernel_base", [f"{define}DEVELOP_TILE=develop_tile_base", *kernel_rounding]),
    ]
    if x86:
        units.append(("develop_kernel.cpp", "kernel_avx2", [f"{define}DEVELOP_TILE=develop_tile_avx2", *have_avx2, *avx2]))

    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / LIBRARY_NAME
    with tempfile.TemporaryDirectory() as tmp:
        objects = []
        for source, name, extra in units:
            obj = Path(tmp) / f"{name}.obj"
            subprocess.run([compiler, *flags, *extra, *name_object(obj), str(SOURCE / source)], check=True)
            objects.append(str(obj))
        built = Path(tmp) / LIBRARY_NAME
        if windows:
            link = [compiler, "/nologo", "/LD", "/MT", *objects, f"/Fe{built}"]
        elif sys.platform == "darwin":
            link = [compiler, "-dynamiclib", "-mmacosx-version-min=14.0", *objects, "-o", str(built)]
        else:
            link = [compiler, "-shared", "-pthread", *objects, "-o", str(built)]
        subprocess.run(link, check=True, cwd=tmp)
        shutil.copyfile(built, target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--required", action="store_true", help="exit with an error if the library cannot be built")
    args = parser.parse_args()
    compiler = find_compiler()
    try:
        if compiler is None:
            raise FileNotFoundError("no C++ compiler found")
        print(f"[native] built {build(compiler)}")
        return 0
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"[native] not built: {exc}. Kestrel will use LibRaw for the whole decode.", file=sys.stderr)
        return 1 if args.required else 0


if __name__ == "__main__":
    raise SystemExit(main())
