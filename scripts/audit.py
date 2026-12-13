#!/usr/bin/env python3
"""Reconstruct reported statistics and check the published rows without using Docker."""
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import sys

def check(ok, message):
    if not ok:
        raise ValueError(message)

def read(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))

def audit(base):
    meta = json.loads((base / "environment.json").read_text(encoding="utf-8"))
    raw = read(base / "raw.csv")
    stats = read(base / "summary.csv")
    check(len(raw) == 4 * meta["repeats"] and len(stats) == 4, "row count mismatch")
    ns = {k: [] for k in "ABCD"}
    expect = meta["queries"]
    for idx in range(meta["repeats"]):
        batch = raw[4*idx:4*idx+4]
        check("".join(r["group"] for r in batch) == meta["order_cycle"][idx % 4], "order")
        check(len({r["checksum"] for r in batch}) == 1 and len(batch[0]["checksum"]) == 16, "checksum")
        for pos, r in enumerate(batch, 1):
            g = r["group"]
            check([r["binary"], r["mode"]] == meta["groups"][g], "mode")
            check(r["sqlite_version"] == meta["sqlite_version"], "version")
            check(int(r["round"]) == idx + 1 and int(r["position"]) == pos, "position")
            check(int(r["seed"]) == meta["first_seed"] + idx, "seed")
            for k in ("rows", "queries", "warmup"):
                check(int(r[k]) == meta[k], k)
            check(int(r["prepares"]) == (expect if g in "AC" else 1), "prepare count")
            check(int(r["hits"]) == expect - expect//100, "hit count")
            t = int(r["elapsed_ns"])
            check(t > 0 and math.isclose(float(r["qps"]), expect*1e9/t), "QPS")
            ns[g].append(t)
    m = {g: median(times) for g, times in ns.items()}
    check({s["group"] for s in stats} == set(ns), "groups")
    for s in stats:
        g = s["group"]
        tests = {"median_ms":m[g]/1e6, "min_ms":min(ns[g])/1e6, "max_ms":max(ns[g])/1e6,
                 "median_qps":median(expect*1e9/t for t in ns[g]),
                 "speedup_vs_A":m["A"]/m[g], "repeats":meta["repeats"]}
        for k, value in tests.items():
            check(math.isclose(float(s[k]), value, rel_tol=1e-10), g + "/" + k)
    print(f"PASS {meta['rows']} rows, {len(raw)} runs | A/D={m['A']/m['D']:.3f}x | "
          f"time saved A->C={1-m['C']/m['A']:.2%}, B->D={1-m['D']/m['B']:.2%}")
    return meta["binary_sha256"]

if __name__ == "__main__":
    if len(sys.argv) > 1:
        for name in sys.argv[1:]:
            audit(Path(name))
    else:
        root = Path(__file__).resolve().parent.parent
        folder = root / "results"
        ref = audit(folder)
        for n in (20000, 1000000):
            check(audit(folder / ("rows-" + str(n))) == ref, "binary hashes differ")
        archive = root / "sqlite-bolt-amd64.tar.gz"
        expected = (root / "image.sha256").read_text().split()[0]
        check(hashlib.sha256(archive.read_bytes()).hexdigest() == expected, "archive digest")
        print("PASS same binaries across scales and valid Docker archive SHA-256")
