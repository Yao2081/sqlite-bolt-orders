#!/usr/bin/env python3
"""Build a scratch Docker context from the pinned Ubuntu 24.04 runtime and our ELF files."""
import argparse
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--build", type=Path, required=True)
p.add_argument("--bolt", type=Path, required=True)
a = p.parse_args()
root = Path(__file__).resolve().parent.parent
ctx = a.build / "context"
ctx.mkdir(parents=True, exist_ok=True)
shutil.copyfile(root / "Dockerfile", ctx / "Dockerfile")
bolt = a.bolt.resolve()
llvmdir = bolt.parent.parent
if sys.version_info[:2] != (3, 12) or not Path("/usr/bin/python3.12").exists():
    sys.exit("Use Ubuntu 24.04 with the system python3 (3.12)")
std = Path("/usr/lib/python3.12")
files = {}
programs = set()


def add(src, dest=None, executable=False):
    src = Path(src)
    dest = str(dest or src).lstrip("/")
    if not src.is_file():
        raise FileNotFoundError(str(src))
    files[dest] = (src.resolve(), 0o755 if executable else 0o644)


def program(src, dest=None):
    add(src, dest, True)
    programs.add(src)


def text(tar, path, content):
    info = tarfile.TarInfo(path)
    data = content.encode()
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


program(bolt, "usr/lib/llvm-18/bin/llvm-bolt")
add(llvmdir / "lib/libbolt_rt_instr.a", "usr/lib/llvm-18/lib/libbolt_rt_instr.a")
program("/usr/bin/python3.12", "usr/bin/python3")
program("/usr/bin/dash", "bin/sh")
for cmd in ("ls", "cat", "sha256sum"):
    program("/usr/bin/" + cmd)
for f in sorted(std.rglob("*.py")):
    if not {"test", "tests", "idlelib", "tkinter", "dist-packages"}.intersection(f.parts):
        add(f)
# No application, user configuration or unrelated Python packages from the build host.
needed = {"_hashlib", "_blake2", "_sha2", "_sha3", "_md5", "_sha1", "_random",
          "math", "binascii", "select", "fcntl", "_posixsubprocess", "_bisect",
          "_json", "_csv", "_struct", "zlib", "_bz2", "_lzma", "_heapq",
          "unicodedata", "array", "_pickle", "_datetime", "grp", "resource"}
for f in sorted((std / "lib-dynload").glob("*.so")):
    if f.name.split(".")[0] in needed:
        program(f)
for name in ("orders", "orders.fresh.bolt", "orders.reuse.bolt"):
    program(a.build / "bin" / name, "opt/app/bin/" + name)
for name in ("run", "measure", "selftest", "profile"):
    add(root / "scripts" / (name + ".py"), "opt/app/scripts/" + name + ".py")
for name in ("src/orders.c", "baseline/src/orders.c", "optimization.patch"):
    add(root / name, "opt/app/" + name)
for name in ("reuse.fdata", "fresh.fdata", "reuse.log", "fresh.log"):
    add(a.build / "training" / name, "opt/app/training/" + name)
for binary in sorted(programs, key=str):
    libs = subprocess.check_output(["ldd", str(binary)], text=True)
    if "not found" in libs:
        sys.exit(libs)
    for lib in re.findall(r"(/\S+)\s+\(0x", libs):
        add(lib, executable=True)
# Keep licence notices for the distributed Ubuntu packages.
for pkg in ("python3.12", "libpython3.12-stdlib", "python3.12-minimal", "libc6",
            "libgcc-s1", "libstdc++6", "gcc-14-base", "libtinfo6", "libzstd1",
            "zlib1g", "liblzma5", "libbz2-1.0", "libssl3t64", "dash", "coreutils",
            "libselinux1", "libpcre2-8-0", "libexpat1"):
    doc = Path("/usr/share/doc") / pkg / "copyright"
    if doc.is_file():
        add(doc)
for f in Path("/usr/share/common-licenses").glob("*"):
    if f.is_file():
        add(f)
add(llvmdir.parent.parent / "share/doc/bolt-18/copyright", "usr/share/doc/bolt-18/copyright")
with tarfile.open(ctx / "runtime.tar", "w", dereference=True) as tar:
    for path, mode in (("tmp", 0o1777), ("results", 0o777)):
        info = tarfile.TarInfo(path)
        info.type = tarfile.DIRTYPE
        info.mode = mode
        tar.addfile(info)
    text(tar, "etc/os-release", 'PRETTY_NAME="SQLite BOLT lab (Ubuntu 24.04 runtime)"\n')
    text(tar, "opt/app/START.txt",
         "docker run --rm --network none sqlite-bolt:1.0\n"
         "Options: --quick / --self-test / --reprofile. Mount /results to save CSV and JSON.\n")
    for name, (src, mode) in sorted(files.items()):
        info = tarfile.TarInfo(name)
        info.mode, info.size = mode, src.stat().st_size
        with src.open("rb") as data:
            tar.addfile(info, data)
print(f"Packaged {len(files)} runtime files into {ctx / 'runtime.tar'}")
