#!/usr/bin/env python3
"""Train two independent layouts from one original ELF. Requires BOLT 18."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def logged(command, log):
    with log.open("w") as output:
        result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"{log.name}: {log.read_text(errors='replace')[-1800:]}")


def train(original, bins, logs, bolt):
    bins.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    if original.resolve() != (bins / "orders").resolve():
        shutil.copyfile(original, bins / "orders")
        (bins / "orders").chmod(0o755)
    logged([bolt, "--version"], logs / "bolt-version.log")
    flags = ["-reorder-blocks=ext-tsp", "-reorder-functions=hfsort+",
             "-split-functions", "-split-all-cold", "-dyno-stats"]
    with tempfile.TemporaryDirectory(prefix="profile-") as scratch:
        tmp = Path(scratch)
        data, instrumented = tmp / "counts.fdata", tmp / "orders.instrumented"
        logged([bolt, original, "-instrument", "-instrumentation-file=" + str(data),
                "-o", instrumented], logs / "instrument.log")
        instrumented.chmod(0o755)
        reference = None
        for mode in ("fresh", "reuse"):
            print("Collecting profile and optimizing", mode, flush=True)
            # Move each file out of the way before the next run. No merged counts.
            cmd = [instrumented, "--mode", mode, "--rows", "20000", "--queries",
                   "300000", "--warmup", "1000", "--seed", "746281"]
            log = logs / (mode + ".json")
            logged(cmd, log)
            stats = json.loads(log.read_text())
            if stats["hits"] != 297000 or (reference and reference != stats["checksum"]):
                raise ValueError("inconsistent training workload")
            reference = stats["checksum"]
            profile = logs / (mode + ".fdata")
            if not data.is_file() or not data.stat().st_size:
                raise RuntimeError("BOLT instrumentation did not produce a profile")
            shutil.move(str(data), str(profile))
            output = bins / ("orders." + mode + ".bolt")
            logged([bolt, original, "-data=" + str(profile), *flags, "-o", output],
                   logs / (mode + ".log"))
            output.chmod(0o755)
    print("Prepared two independent BOLT binaries.", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original", type=Path, required=True)
    p.add_argument("--bin-dir", type=Path, required=True)
    p.add_argument("--logs", type=Path, required=True)
    p.add_argument("--bolt", default=os.environ.get("BOLT", "llvm-bolt"))
    a = p.parse_args()
    train(a.original, a.bin_dir, a.logs, a.bolt)
