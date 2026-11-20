#!/usr/bin/env bash
# Build each G2 library as an instrumented static archive INSIDE the sandbox (SPEC E1/E2).
# Source: third_party/src/<lib> bound read-only at /src. Output: third_party/build/<lib>/{lib<lib>.a,include/}
# (third_party/build is the read-only /deps bind for gate jobs).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SB="$ROOT/tools/sandbox_run"
N="${FORGE_LLVM_N:-23}"
LIBF="-fsanitize=fuzzer-no-link,address,undefined -fno-sanitize-recover=undefined -g -O1 -fno-omit-frame-pointer"

# name | sources (relative to /src) | extra cflags | headers to export
recipes=(
  "cjson|cJSON.c||cJSON.h"
  "inih|ini.c||ini.h"
  "libyaml|src/api.c src/dumper.c src/emitter.c src/loader.c src/parser.c src/reader.c src/scanner.c src/writer.c|-I/src/include -I/src/src -DYAML_VERSION_MAJOR=0 -DYAML_VERSION_MINOR=2 -DYAML_VERSION_PATCH=5 -DYAML_VERSION_STRING='\"0.2.5\"' -DYAML_DECLARE_STATIC|include/yaml.h"
  "parson|parson.c||parson.h"
  "libcsv|libcsv.c||csv.h"
)

for r in "${recipes[@]}"; do
  IFS='|' read -r name srcs extra hdrs <<<"$r"
  src="$ROOT/third_party/src/$name"; out="$ROOT/third_party/build/$name"
  [[ -d "$src" ]] || { echo "build_libs: $name not fetched (run scripts/fetch_libs.sh)" >&2; exit 1; }
  rm -rf "$out"; mkdir -p "$out/include"
  script="set -e; objs=''; for s in $srcs; do o=\$(basename \$s .c).o; clang-$N $LIBF $extra -I/src -c /src/\$s -o \$o; objs=\"\$objs \$o\"; done; llvm-ar rcs lib$name.a \$objs; rm -f \$objs; for h in $hdrs; do cp /src/\$h include/; done"
  t0=$(date +%s)
  if "$SB" --job "$out" --ro-src "$src" --timeout 300 -- /bin/sh -c "$script" > "$out/build.log" 2>&1; then
    echo "build_libs: $name ok ($(( $(date +%s)-t0 ))s) $(du -h "$out/lib$name.a" | cut -f1) headers: $(ls "$out/include" | tr '\n' ' ')"
  else
    echo "build_libs: $name FAILED (see $out/build.log)" >&2; tail -20 "$out/build.log" >&2; exit 1
  fi
done
