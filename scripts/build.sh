#!/usr/bin/env bash
# Run from Ubuntu 24.04 x86_64. Does not install packages or write to /usr.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
B=$(realpath -m "${BUILD_DIR:-build}")
export BOLT="${BOLT:-/usr/lib/llvm-18/bin/llvm-bolt}"
test "$(uname -m)" = x86_64
test -x "$BOLT" || { echo "Set BOLT to an absolute llvm-bolt-18 path" >&2; exit 1; }
mkdir -p "$B"/{bin,training,src,context}
echo "1d3049dd0f830a025a53105fc79fd2ab9431aea99e137809d064d8ee8356b032  vendor/sqlite-amalgamation-3500400.zip" | sha256sum -c -
python3 -m zipfile -e vendor/sqlite-amalgamation-3500400.zip "$B"
cp baseline/src/orders.c "$B/src/orders.c"
(cd "$B" && patch --batch --fuzz=0 -p1 < "$ROOT/optimization.patch")
cmp "$B/src/orders.c" src/orders.c
cd "$B"
INC=sqlite-amalgamation-3500400
opts=(-O3 -fno-reorder-blocks-and-partition -fno-pie -DNDEBUG)
gcc "${opts[@]}" -c "$INC/sqlite3.c" -o sqlite3.o
link() {
    gcc "${opts[@]}" -I "$INC" -std=c11 -Wall -Wextra -Werror "$1" sqlite3.o \
        -o "$2" -no-pie -Wl,--emit-relocs,--no-relax -ldl -lpthread -lm
}
link src/orders.c bin/orders
link "$ROOT/baseline/src/orders.c" baseline-orders
readelf -SW bin/orders | grep '\.rela\.text'
PATH="$(dirname "$BOLT"):$PATH" python3 "$ROOT/scripts/profile.py" --bolt "$(basename "$BOLT")" --original bin/orders --bin-dir bin --logs training
for f in bin/orders.*.bolt; do readelf -SW "$f" | grep '\.note\.bolt_info'; done
python3 "$ROOT/scripts/selftest.py" --bin-dir bin --baseline ./baseline-orders
python3 "$ROOT/scripts/runtime.py" --build . --bolt "$BOLT"
echo "Ready to build the offline image: docker build -t sqlite-bolt:1.0 $B/context"
