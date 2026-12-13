#!/usr/bin/env python3
"""Optional native Ubuntu 24.04 / WSL test using the same verified executables as Docker."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

project = Path(__file__).resolve().parent.parent
expected = json.loads((project / "results/environment.json").read_text())["binary_sha256"]
archive = project / "sqlite-bolt-amd64.tar.gz"
if hashlib.sha256(archive.read_bytes()).hexdigest() != (project / "image.sha256").read_text().split()[0]:
    sys.exit("Image archive SHA-256 mismatch")
names = ("orders", "orders.fresh.bolt", "orders.reuse.bolt")
with tempfile.TemporaryDirectory(prefix="orders-local-") as temp:
    with tarfile.open(archive, "r:gz") as image:
        manifest = json.load(image.extractfile("manifest.json"))[0]
        if manifest["RepoTags"] != ["sqlite-bolt:1.0"] or len(manifest["Layers"]) != 1:
            sys.exit("Unexpected Docker archive")
        with tarfile.open(fileobj=image.extractfile(manifest["Layers"][0]), mode="r|") as layer:
            for member in layer:
                if not member.isfile() or member.name not in ["opt/app/bin/" + n for n in names]:
                    continue
                name = member.name.split("/")[-1]
                data = layer.extractfile(member).read()
                if hashlib.sha256(data).hexdigest() != expected[name]:
                    sys.exit("ELF SHA-256 mismatch: " + name)
                dest = Path(temp, name)
                dest.write_bytes(data)
                dest.chmod(0o700)
    if not all(Path(temp, n).is_file() for n in names):
        sys.exit("Expected ELF missing")
    print("Native Linux run | verified 3 ELF files from sqlite-bolt:1.0", flush=True)
    if sys.argv[1:] == ["--self-test"]:
        cmd = [sys.executable, project/"scripts/selftest.py", "--bin-dir", temp]
    else:
        cmd = [sys.executable, project/"scripts/measure.py", "--bin-dir", temp,
               "--out", project/"rerun-local", *sys.argv[1:]]
    sys.exit(subprocess.call(cmd))
