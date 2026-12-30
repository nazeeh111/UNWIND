"""Build an isolated local application from python.org CPython and the macOS SDK."""

from __future__ import annotations

import os
import platform
import plistlib
import py_compile
import shutil
import struct
import subprocess
import sys
import sysconfig
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
qa = "--qa" in sys.argv
WORK = ROOT / ".work"
OUT = (WORK / "qa" if qa else ROOT / "dist") / "UNWIND.app"
STAGE = WORK / ("qa-unsigned" if qa else "local-unsigned")
CONTENTS = STAGE / "Contents"
RES = CONTENTS / "Resources"
FRAME = CONTENTS / "Frameworks"
BIN = CONTENTS / "MacOS"
FV = Path(sys.base_prefix)
STDLIB = Path(sysconfig.get_path("stdlib"))
NATIVE = Path(sysconfig.get_config_var("DESTSHARED"))
ARCH = platform.machine()
MODULES = (
    "array _bisect _blake2 _bz2 _csv _ctypes _datetime _decimal _heapq _hmac "
    "_json _lzma _md5 _opcode _pickle _posixsubprocess _queue _random _sha1 _sha2 _sha3 "
    "_sqlite3 _statistics _struct _typing _uuid _zoneinfo binascii fcntl grp math "
    "pyexpat select unicodedata zlib"
).split()


def call(*parts):
    subprocess.run([str(p) for p in parts], check=True, cwd=ROOT)


def sign(path):
    call("codesign", "--force", "--sign", "-", "--timestamp=none", path)


def binary(src, dest):
    if dest.exists() and dest.stat().st_mtime_ns > src.stat().st_mtime_ns:
        if subprocess.run(["codesign", "--verify", dest], stderr=subprocess.DEVNULL).returncode == 0:
            return
    if len(subprocess.check_output(["lipo", "-archs", src], text=True).split()) > 1:
        call("lipo", src, "-thin", ARCH, "-output", dest)
    else:
        shutil.copyfile(src, dest)
    dest.chmod(0o755)
    if dest.name == "libpython.dylib":
        call("install_name_tool", "-id", "@executable_path/../Frameworks/libpython.dylib", dest)
    deps = subprocess.check_output(["otool", "-L", dest], text=True).splitlines()[1:]
    for dep in deps:
        path = dep.strip().split(" (compatibility")[0]
        if path.startswith(("/usr/lib/", "/System/", "@")):
            continue
        if path == str(FV / "Python"):
            call(
                "install_name_tool",
                "-change",
                path,
                "@executable_path/../Frameworks/libpython.dylib",
                dest,
            )
        else:
            raise RuntimeError(f"Unexpected non-system dependency on {path} from {dest}")
    sign(dest)


def standard_library(destination):
    """Avoid compiling hundreds of modules in every private child process.

    Include inspectable sources and matching checked-hash bytecode. Use relative
    paths in tracebacks. A failed build cannot leave a partial import archive.
    """
    exclude = set(
        "site-packages __pycache__ test tests idlelib turtle turtledemo tkinter ensurepip venv lib2to3 _pyrepl pydoc_data unittest".split()
    )
    with tempfile.NamedTemporaryFile(dir=WORK, suffix=".pyc") as scratch:
        with tempfile.NamedTemporaryFile(dir=WORK, delete=False, suffix=".zip") as staged:
            archive = Path(staged.name)
        try:
            with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
                for current, dirs, files in os.walk(STDLIB):
                    dirs[:] = sorted(set(dirs) - exclude)
                    for filename in sorted(files):
                        if not filename.endswith(".py"):
                            continue
                        src = Path(current) / filename
                        member = src.relative_to(STDLIB).as_posix()
                        py_compile.compile(
                            str(src),
                            cfile=scratch.name,
                            dfile="stdlib/" + member,
                            doraise=True,
                            optimize=0,
                            invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
                        )
                        z.write(src, member)
                        z.write(scratch.name, member + "c")
            archive.chmod(0o644)
            archive.replace(destination)
        finally:
            archive.unlink(missing_ok=True)


def package():
    if not (FV / "Python").is_file() or sys.version_info[:2] != (3, 14):
        raise SystemExit("Build with python.org Python 3.14 on macOS.")
    if OUT.exists() and not (OUT / "Contents/Resources/UNWIND.local").is_file():
        raise SystemExit("Choose a clean destination for the local build.")
    for folder in (
        WORK / "swift-cache",
        WORK / "UNWIND.iconset",
        RES / "core/unwind",
        RES / "core/unwind/data",
        RES / "ui",
        FRAME / "modules",
        BIN,
    ):
        folder.mkdir(exist_ok=True, parents=True)
    (RES / "UNWIND.local").write_text("Local build\n")
    for name in ("seating.json", "rentals.json", "harbor.json"):
        shutil.copyfile(ROOT / "unwind/data" / name, RES / "core/unwind/data" / name)
    for src in (ROOT / "unwind").glob("*.py"):
        shutil.copyfile(src, RES / "core/unwind" / src.name)
    for src in (ROOT / "ui").glob("*"):
        if src.suffix in (".html", ".css", ".js"):
            shutil.copyfile(src, RES / "ui" / src.name)
    shutil.copyfile(STDLIB / "LICENSE.txt", RES / "Python-License.txt")
    if (ROOT / "LICENSE").exists():
        shutil.copyfile(ROOT / "LICENSE", RES / "UNWIND-License.txt")
    info = {
        "CFBundleExecutable": "UNWIND",
        "CFBundleName": "UNWIND",
        "CFBundleIdentifier": "org.unwind.local.qa" if qa else "org.unwind.local",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "3",
        "CFBundleShortVersionString": "0.3.0",
        "LSMinimumSystemVersion": "14.0",
        "CFBundleIconFile": "UNWIND.icns",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "NSHumanReadableCopyright": "UNWIND · local preview",
    }
    (CONTENTS / "Info.plist").write_bytes(plistlib.dumps(info))
    standard_library(RES / "stdlib.zip")
    binary(FV / "Python", FRAME / "libpython.dylib")
    for mod in MODULES:
        for path in NATIVE.glob(mod + ".*.so"):
            binary(path, FRAME / "modules" / path.name)
    opts = ["-module-cache-path", WORK / "swift-cache", "-target", ARCH + "-apple-macosx14.0"]
    library = WORK / "UNWINDVault.dylib"
    if not library.exists() or Path("mac/Vault.swift").stat().st_mtime_ns > library.stat().st_mtime_ns:
        call(
            "swiftc",
            "-swift-version",
            "5",
            "-O",
            *opts,
            "-emit-library",
            "-Xlinker",
            "-install_name",
            "-Xlinker",
            "@rpath/UNWINDVault.dylib",
            "mac/Vault.swift",
            "-o",
            library,
        )
        sign(library)
    shutil.copy(library, FRAME / library.name)
    if (
        not (RES / "UNWIND.icns").exists()
        or (ROOT / "mac/icon.swift").stat().st_mtime > (RES / "UNWIND.icns").stat().st_mtime
    ):
        if (
            not (WORK / "icon").exists()
            or (ROOT / "mac/icon.swift").stat().st_mtime > (WORK / "icon").stat().st_mtime
        ):
            call("swiftc", *opts, "mac/icon.swift", "-o", WORK / "icon")
        call(WORK / "icon", WORK / "UNWIND.iconset")
        chunks = []
        for size, plain, retina in [
            (16, "icp4", "ic11"),
            (32, "icp5", "ic12"),
            (128, "ic07", "ic13"),
            (256, "ic08", "ic14"),
            (512, "ic09", "ic10"),
        ]:
            for tag, suffix in [(plain, ""), (retina, "@2x")]:
                png = (WORK / "UNWIND.iconset" / f"icon_{size}x{size}{suffix}.png").read_bytes()
                chunks.append(struct.pack(">4sI", tag.encode(), len(png) + 8) + png)
        body = b"".join(chunks)
        (RES / "UNWIND.icns").write_bytes(struct.pack(">4sI", b"icns", len(body) + 8) + body)
    core = BIN / "unwind-core"
    shell = BIN / "UNWIND"
    if not core.exists() or (ROOT / "mac/core.c").stat().st_mtime_ns > core.stat().st_mtime_ns:
        call(
            "clang",
            "-O2",
            "-mmacosx-version-min=14.0",
            "-I",
            sysconfig.get_path("include"),
            "mac/core.c",
            "-L",
            FRAME,
            "-lpython",
            "-o",
            core,
        )
        sign(core)
    sources = ["mac/main.swift"] + (["mac/QA.swift"] if qa else [])
    if not shell.exists() or any(
        Path(s).stat().st_mtime_ns > shell.stat().st_mtime_ns for s in sources
    ):
        call(
            "swiftc",
            "-swift-version",
            "5",
            "-O",
            *opts,
            *(["-D", "QA"] if qa else []),
            *sources,
            "-o",
            shell,
        )
    # A cloud-file provider may add FinderInfo as soon as the name ends in .app.
    # Sign the clean tree and copy exactly those file bytes and modes.
    sign(STAGE)
    call("codesign", "--verify", "--deep", "--strict", STAGE)
    shutil.copytree(STAGE, OUT, copy_function=shutil.copy, dirs_exist_ok=True)
    call("codesign", "--verify", "--deep", OUT)
    assert {f.relative_to(STAGE): f.read_bytes() for f in STAGE.rglob("*") if f.is_file()} == {
        f.relative_to(OUT): f.read_bytes() for f in OUT.rglob("*") if f.is_file()
    }
    call(OUT / "Contents/MacOS/unwind-core", "--version")
    print(OUT)


if __name__ == "__main__":
    package()
