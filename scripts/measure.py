#!/usr/bin/env python3
"""Run and validate the four SQLite order lookup experiments on one Linux CPU."""
import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import time


GROUPS = {
    "A": ("orders",            "fresh"),
    "B": ("orders",            "reuse"),
    "C": ("orders.fresh.bolt", "fresh"),
    "D": ("orders.reuse.bolt", "reuse"),
}
# Each order is followed by its reverse. In four rounds every group occupies
# every position once and every directed pair occurs once within a round.
ORDERS = ("ABDC", "CDBA", "BCAD", "DACB")
SEED = 20261214


def options():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bin-dir", default="/opt/app/bin")
    p.add_argument("--out", default="/results")
    p.add_argument("--quick", action="store_true",
                   help="smoke test only (2 rounds, 20000 measured queries each)")
    p.add_argument("--repeats", type=int, help="rounds, default 8")
    p.add_argument("--queries", type=int, help="timed lookups per run, default 300000")
    p.add_argument("--rows", type=int, default=200000)
    p.add_argument("--warmup", type=int, default=10000)
    p.add_argument("--cpu", type=int, help="logical CPU, default first allowed CPU")
    args = p.parse_args()
    if args.repeats is None:
        args.repeats = 2 if args.quick else 8
    if args.queries is None:
        args.queries = 20000 if args.quick else 300000
    if min(args.repeats, args.queries, args.rows) < 1 or args.warmup < 0:
        p.error("rows, queries and repeats must be positive, warmup must be nonnegative")
    return args


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read().strip()
    except OSError:
        return ""


def read_field(path, key, sep=":"):
    for line in read_text(path).splitlines():
        name, _, value = line.partition(sep)
        if name.strip() == key:
            return value.strip().strip('"')
    return None


def environment(args):
    allowed = sorted(os.sched_getaffinity(0))
    if args.cpu is None:
        args.cpu = allowed[0]
    if args.cpu not in allowed:
        raise ValueError(f"CPU {args.cpu} outside allowed set {allowed}")
    os.sched_setaffinity(0, {args.cpu})  # Each benchmark child inherits this mask.
    if os.sched_getaffinity(0) != {args.cpu}:
        raise RuntimeError("cannot confirm CPU affinity")
    hashes = {}
    for name, _ in GROUPS.values():
        if name not in hashes:
            with open(os.path.join(args.bin_dir, name), "rb") as f:
                hashes[name] = hashlib.sha256(f.read()).hexdigest()
    return {
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": read_field("/etc/os-release", "PRETTY_NAME", "="),
        "kernel": os.uname().release,
        "arch": os.uname().machine,
        "python": sys.version.split()[0],
        "cpu_model": read_field("/proc/cpuinfo", "model name"),
        "allowed_cpus": allowed,
        "cpu": args.cpu,
        "mem_total": read_field("/proc/meminfo", "MemTotal"),
        "cpu_max": read_text("/sys/fs/cgroup/cpu.max") or None,
        "memory_max": read_text("/sys/fs/cgroup/memory.max") or None,
        "binary_sha256": hashes,
        "rows": args.rows,
        "queries": args.queries,
        "warmup": args.warmup,
        "quick": args.quick,
        "repeats": args.repeats,
        "first_seed": SEED,
        "seed_increment": 1,
        "order_cycle": ORDERS,
        "groups": GROUPS,
    }


def measure(args, group, seed):
    binary, mode = GROUPS[group]
    expected = dict(mode=mode, rows=args.rows, queries=args.queries,
                    warmup=args.warmup, seed=seed)
    cmd = [os.path.join(args.bin_dir, binary)]
    for name, value in expected.items():
        cmd.extend(["--" + name, str(value)])
    result = subprocess.run(cmd, stdout=subprocess.PIPE, check=True, text=True)
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise ValueError(f"{group}: expected a JSON object")
    expected["prepares"] = args.queries if mode == "fresh" else 1
    for name, value in expected.items():
        got = data.get(name)
        if type(got) is not type(value) or got != value:
            raise ValueError(f"{group}: {name} expected {value!r}, got {got!r}")
    elapsed, hits = data.get("elapsed_ns"), data.get("hits")
    checksum = data.get("checksum")
    if type(elapsed) is not int or elapsed <= 0:
        raise ValueError(f"{group}: bad elapsed_ns {elapsed!r}")
    if type(hits) is not int or hits != args.queries - args.queries // 100:
        raise ValueError(f"{group}: bad hits {hits!r}")
    if not isinstance(checksum, str) or not checksum.strip():
        raise ValueError(f"{group}: missing checksum")
    return dict(group=group, binary=binary, **expected, elapsed_ns=elapsed,
                hits=hits, checksum=checksum, qps=args.queries * 1e9 / elapsed,
                sqlite_version=data.get("sqlite_version", ""))


def median(values):
    x = sorted(values)
    return (x[(len(x) - 1) // 2] + x[len(x) // 2]) / 2


def summarize(raw):
    rows = []
    medians = {}
    print("\nGroup  Mode     Rounds    Median ms      Range ms       Median QPS   vs A")
    for group, (binary, mode) in GROUPS.items():
        samples = [row for row in raw if row["group"] == group]
        ms = [row["elapsed_ns"] / 1e6 for row in samples]
        medians[group] = m = median(ms)
        qps = median(row["qps"] for row in samples)
        speed = medians["A"] / m
        rows.append(dict(group=group, mode=mode, binary=binary, repeats=len(ms),
                         median_ms=m, min_ms=min(ms), max_ms=max(ms),
                         median_qps=qps, speedup_vs_A=speed))
        print(f"{group:^5}  {mode:5}    {len(ms):4d}    {m:10.3f}    "
              f"{min(ms):7.2f}-{max(ms):7.2f}    {qps:11,.0f}  {speed:5.3f}x")
    for before, after in (("A", "C"), ("B", "D")):
        fraction = medians[after] / medians[before]
        print(f"BOLT {GROUPS[before][1]} {before}->{after}: "
              f"time change {(fraction - 1) * 100:+.2f}%, speedup {1 / fraction:.4f}x")
    return rows


def save_csv(directory, name, records):
    with open(os.path.join(directory, name), "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def main():
    args = options()
    env = environment(args)
    os.makedirs(args.out, exist_ok=True)
    print(f"CPU {args.cpu} | {args.rows} rows | {args.warmup} warm-up | "
          f"{args.queries} queries | {args.repeats} rounds", flush=True)
    if args.quick:
        print("Quick check only. Use the full run for performance comparisons.")
    raw = []
    for index in range(args.repeats):
        order = ORDERS[index % len(ORDERS)]
        seed = SEED + index
        reference = None
        for pos, group in enumerate(order, 1):
            row = measure(args, group, seed)
            identity = row["hits"], row["checksum"]
            if reference is None:
                reference = identity
            elif identity != reference:
                raise ValueError(f"seed {seed}, group {group}: hits/checksum mismatch, "
                                 f"{identity} vs {reference}")
            raw.append(dict(round=index + 1, position=pos, **row))
        print(f"Round {index + 1}/{args.repeats}  {order}  seed={seed}  "
              f"hits={reference[0]}  checksum={reference[1]}  PASS", flush=True)
    summary = summarize(raw)
    env["sqlite_version"] = raw[0]["sqlite_version"]
    save_csv(args.out, "raw.csv", raw)
    save_csv(args.out, "summary.csv", summary)
    with open(os.path.join(args.out, "environment.json"), "w", encoding="utf-8") as f:
        json.dump(env, f, indent=2)
        f.write("\n")
    print(f"Validated all {len(raw)} runs. Results saved to {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Benchmark failed: {exc}")
