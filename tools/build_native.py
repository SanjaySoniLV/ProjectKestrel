"""Build the native RAW libraries that kestrel_analyzer/ loads through ctypes.

    python tools/build_native.py [--required] [--nikon-he]

* raw_develop: Kestrel's own demosaic and colour conversion (analyzer/native/).
* raw_reader: LibRaw at a pinned commit plus the patches in analyzer/native/libraw/,
  which opens and unpacks the files. The source is fetched with git, which checks it
  against the commit hash, into .native-build/.

Writes to analyzer/kestrel_analyzer/native/, which the PyInstaller specs bundle with the
rest of kestrel_analyzer/. Needs git and a C++ compiler: clang-cl from LLVM plus the
Visual Studio C++ build tools on Windows, clang++ or g++ elsewhere. Kestrel runs without
either library, so a failed build is an error only with --required.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import functools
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

from kestrel_analyzer.native_library import file_name  # noqa: E402

LIBRAW_URL = "https://github.com/LibRaw/LibRaw.git"
LIBRAW_COMMIT = "a8f6488f4403ea3bd8d7ec6b16e904b2e82b89b3"

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
X86 = platform.machine().lower() in ("amd64", "x86_64")
DEFINE = "/D" if WINDOWS else "-D"
INCLUDE = "/I" if WINDOWS else "-I"
MAC_TARGET = ["-mmacosx-version-min=14.0"] if MAC else []


def find_compiler() -> str:
    if WINDOWS:
        llvm = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LLVM" / "bin" / "clang-cl.exe"
        found = shutil.which("clang-cl") or (str(llvm) if llvm.is_file() else None)
    else:
        found = shutil.which("clang++") or shutil.which("g++")
    if found is None:
        raise FileNotFoundError("no C++ compiler found")
    return found


def base_flags() -> list[str]:
    if WINDOWS:
        return [
            # /MT links the C++ runtime in, so the DLLs have no redistributable to miss.
            "/nologo", "/c", "/O2", "/MT", "/EHsc", "/std:c++17",
            # Microsoft's headers reject any clang older than the newest one, although this code
            # needs nothing recent. A real incompatibility would still fail to compile.
            "/D_ALLOW_COMPILER_AND_STL_VERSION_MISMATCH",
        ]
    return ["-c", "-O3", "-std=c++17", "-fPIC", "-fvisibility=hidden", *MAC_TARGET]


def compile_and_link(compiler: str, name: str, units: list[tuple[Path, str, list[str]]], libs: list[str]) -> Path:
    """Compile (source, object name, extra flags) units in parallel into one shared library."""
    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / file_name(name)
    with tempfile.TemporaryDirectory() as tmp:

        def compile_one(unit: tuple[Path, str, list[str]]) -> str:
            source, object_name, extra = unit
            obj = Path(tmp) / f"{object_name}.obj"
            to_object = [f"/Fo{obj}"] if WINDOWS else ["-o", str(obj)]
            subprocess.run([compiler, *base_flags(), *extra, *to_object, str(source)], check=True)
            return str(obj)

        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            objects = list(pool.map(compile_one, units))
        built = Path(tmp) / target.name
        if WINDOWS:
            link = [compiler, "/nologo", "/LD", "/MT", *objects, f"/Fe{built}", *libs]
        elif MAC:
            link = [compiler, "-dynamiclib", *MAC_TARGET, *objects, "-o", str(built), *libs]
        else:
            link = [compiler, "-shared", "-pthread", *objects, "-o", str(built), *libs]
        subprocess.run(link, check=True, cwd=tmp)
        shutil.copyfile(built, target)
    return target


def build_raw_develop(compiler: str) -> Path:
    contract = "/clang:-ffp-contract=" if WINDOWS else "-ffp-contract="
    flags = [*(["/clang:-O3"] if WINDOWS else []), f"{contract}off"]
    # LibRaw's arm64 builds fuse multiply-adds, its x86 builds do not. The kernel follows it on
    # each; the rest of the library never fuses, because it has to match NumPy.
    kernel_flags = [*flags, *([] if X86 else [f"{contract}on"])]
    have_avx2 = [f"{DEFINE}KESTREL_HAVE_AVX2"] if X86 else []
    variants = [("base", kernel_flags)]
    if X86:
        variants.append(("avx2", [*kernel_flags, *have_avx2, "/arch:AVX2" if WINDOWS else "-mavx2"]))
    units = [(SOURCE / f"{name}.cpp", name, [*flags, *have_avx2]) for name in ("raw_develop", "xtrans_develop")]
    for kernel, entry in (("develop_kernel", "develop_tile"), ("xtrans_kernel", "xtrans_tile")):
        for variant, extra in variants:
            define = f"{DEFINE}{entry.upper()}={entry}_{variant}"
            units.append((SOURCE / f"{kernel}.cpp", f"{kernel}_{variant}", [*extra, define]))
    return compile_and_link(compiler, "raw_develop", units, [])


def fetch_libraw() -> Path:
    """A checkout of the pinned commit with our patches applied, reused while neither changes."""
    patches = sorted((SOURCE / "libraw").glob("*.patch"))
    wanted = LIBRAW_COMMIT + "".join(f"\n{p.name}\n{p.read_text(encoding='utf-8')}" for p in patches)
    checkout = ROOT / ".native-build" / "libraw"
    stamp = checkout / ".kestrel-stamp"
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == wanted:
        return checkout

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "core.autocrlf=false", *args], check=True, cwd=checkout)

    checkout.mkdir(parents=True, exist_ok=True)
    git("init", "-q")
    git("fetch", "-q", "--depth", "1", LIBRAW_URL, LIBRAW_COMMIT)
    git("checkout", "-q", "--force", "FETCH_HEAD")
    git("clean", "-fdq")
    for patch in patches:
        git("apply", str(patch))
    stamp.write_text(wanted, encoding="utf-8")
    return checkout


def build_raw_reader(compiler: str, nikon_he: bool = False) -> Path:
    libraw = fetch_libraw()
    sources = [p for p in [*libraw.glob("src/*.cpp"), *libraw.glob("src/*/*.cpp")] if not p.stem.endswith("_ph")]
    quiet = "/w" if WINDOWS else "-w"
    # LIBRAW_NODLL: LibRaw's own API stays private, only raw_reader.cpp is exported.
    common = [f"{INCLUDE}{libraw}", f"{DEFINE}LIBRAW_NODLL", *(["/DWIN32", "/DNOMINMAX"] if WINDOWS else [])]
    if nikon_he:
        common.append(f"{DEFINE}KESTREL_NIKON_HE")
    else:
        sources = [p for p in sources if p.stem != "nikonhe"] + [SOURCE / "libraw" / "no_nikon_he.cpp"]
    units = [(SOURCE / "libraw" / "raw_reader.cpp", "raw_reader", common)]
    units += [(p, f"{p.parent.name}_{p.stem}", [*common, quiet]) for p in sorted(sources)]
    built = compile_and_link(compiler, "raw_reader", units, ["ws2_32.lib"] if WINDOWS else [])
    # The licences ask for their text to travel with the binary.
    licences = OUTPUT / "licenses"
    licences.mkdir(exist_ok=True)
    for text in (SOURCE / "libraw" / "NOTICES.md", *(libraw / n for n in ("COPYRIGHT", "LICENSE.LGPL", "LICENSE.CDDL"))):
        shutil.copyfile(text, licences / text.name)
    return built


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--required", action="store_true", help="exit with an error if a library cannot be built")
    parser.add_argument(
        "--nikon-he", action="store_true",
        help="include LibRaw's Nikon HE/HE* decoder (for testing: see analyzer/native/libraw/no_nikon_he.cpp)",
    )
    args = parser.parse_args()
    failed = False
    builds = (build_raw_develop, functools.partial(build_raw_reader, nikon_he=args.nikon_he))
    for build, name in zip(builds, ("raw_develop", "raw_reader"), strict=True):
        try:
            print(f"[native] built {build(find_compiler())}", flush=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            failed = True
            print(f"[native] {name} failed: {exc}. Kestrel will use rawpy instead.", file=sys.stderr)
    return 1 if failed and args.required else 0


if __name__ == "__main__":
    raise SystemExit(main())
