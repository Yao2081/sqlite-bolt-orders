#!/usr/bin/env python3
"""Verify order query programs against a Python implementation of the workload."""
import argparse
import json
import subprocess
from pathlib import Path

MASK = (1 << 64) - 1


def oracle(rows, count, seed):
    # Derive the i-th key directly, without carrying a mutable PRNG state.
    digest = 14695981039346656037
    for i in range(1, count + 1):
        x = (seed + i * 0x9E3779B97F4A7C15) & MASK
        x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & MASK
        key = 1 + (x ^ (x >> 31)) % rows
        if i % 100 == 0:
            values = (key + rows,)
        else:
            values = (key, 1 + key * 7919 % 50000, 100 + key * 104729 % 999900, key % 5)
        for value in values:
            digest = ((digest ^ value) * 1099511628211) & MASK
    return count - count // 100, f"{digest:016x}"


def invoke(binary, args, expected_rc):
    cmd = [str(binary)] + list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != expected_rc:
        raise SystemExit(f"FAIL {cmd}: expected exit {expected_rc}, got {proc.returncode}: {proc.stderr}")
    return proc.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", required=True, type=Path)
    parser.add_argument("--baseline", type=Path, help="optional pre-patch executable")
    args = parser.parse_args()
    root = args.bin_dir.resolve()
    targets = [
        (root / "orders", "fresh"),
        (root / "orders", "reuse"),
        (root / "orders.fresh.bolt", "fresh"),
        (root / "orders.reuse.bolt", "reuse"),
    ]
    if args.baseline:
        targets.append((args.baseline.resolve(), "fresh"))

    cases = [(1, 1, 0), (1, 100, 1), (137, 101, 4294967295), (2048, 5007, 20261214)]
    invalid = [("--rows", "0"), ("--queries", "0"), ("--warmup", "-1"),
               ("--seed", "4294967296"), ("--mode", "other"), ("--rows",)]
    tests = 0
    for binary, mode in targets:
        for rows, count, seed in cases:
            hits, checksum = oracle(rows, count, seed)
            for warmup in (0, 123):
                options = dict(mode=mode, rows=rows, queries=count, seed=seed, warmup=warmup)
                flags = [part for key, value in options.items() for part in ("--" + key, str(value))]
                result = json.loads(invoke(binary, flags, 0))
                expected = dict(options, hits=hits, checksum=checksum, prepares=count if mode == "fresh" else 1)
                for key, value in expected.items():
                    if result.get(key) != value:
                        raise SystemExit(f"FAIL {binary} {options}: expected {key}={value}, got {result}")
                tests += 1
        print(f"PASS {binary.name} ({mode}): checksums, hits, preparation counts, warm-up independence")

    for binary in sorted({path for path, _ in targets}):
        for flags in invalid:
            invoke(binary, flags, 2)
            tests += 1
    if args.baseline:
        invoke(args.baseline.resolve(), ["--mode", "reuse"], 2)
        tests += 1
    print(f"PASS {tests} checks including invalid arguments across {len(targets)} program/mode combinations")


if __name__ == "__main__":
    main()
