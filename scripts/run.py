#!/usr/bin/env python3
"""Pass through measurement options, optionally regenerating both layouts."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BINS = Path(os.getenv("ORDER_BINS", HERE.parent / "bin"))
args = sys.argv[1:]
if "--help" in args or "-h" in args:
    print("Extra options: --self-test (functional tests only), "
          "--reprofile (collect and optimize again before timing).", flush=True)
if "--self-test" in args:
    if len(args) != 1:
        sys.exit("Use --self-test alone")
    sys.exit(subprocess.call([sys.executable, HERE / "selftest.py", "--bin-dir", BINS]))
with tempfile.TemporaryDirectory(prefix="sqlite-study-") as tmp:
    if "--reprofile" in args:
        args.remove("--reprofile")
        new = Path(tmp) / "bin"
        out = Path("/results")
        for i, arg in enumerate(args):
            if arg == "--out" and i + 1 < len(args):
                out = Path(args[i+1])
            elif arg.startswith("--out="):
                out = Path(arg.split("=", 1)[1])
        subprocess.run([sys.executable, HERE / "profile.py", "--original", BINS / "orders",
                        "--bin-dir", new, "--logs", out / "training"], check=True)
        BINS = new
    sys.exit(subprocess.call([sys.executable, HERE / "measure.py", "--bin-dir", BINS, *args]))
