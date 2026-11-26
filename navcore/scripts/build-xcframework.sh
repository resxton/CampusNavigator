#!/usr/bin/env bash
#
# Собирает NavCoreFFI.xcframework (iOS-устройство + симулятор arm64) и Swift-привязки UniFFI.
#
#   scripts/build-xcframework.sh [OUT_DIR]      # по умолчанию ./build/ios
#
# Нужен rustup-toolchain с целями aarch64-apple-ios и aarch64-apple-ios-sim:
#   rustup target add aarch64-apple-ios aarch64-apple-ios-sim
# (cargo из rustup, а не из Homebrew: в Homebrew-сборке нет iOS-целей).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/build/ios}"
export PATH="$HOME/.cargo/bin:$PATH"   # rustc/cargo из rustup (в Homebrew нет iOS-целей)
CARGO="${CARGO:-cargo}"
NAME=navcore_ffi

cd "$ROOT"
for target in aarch64-apple-ios aarch64-apple-ios-sim; do
  "$CARGO" build --release -p navcore-ffi --target "$target"
done
# Хостовая сборка нужна только генератору привязок (читает метаданные из библиотеки)
"$CARGO" build --release -p navcore-ffi --features bindgen --bin uniffi-bindgen

rm -rf "$OUT" && mkdir -p "$OUT/swift" "$OUT/headers"
# Formatting generated bindings is unnecessary and can hang in Xcode swift-format.
"$CARGO" run --release -q -p navcore-ffi --features bindgen --bin uniffi-bindgen -- \
  generate --no-format --library "target/aarch64-apple-ios/release/lib${NAME}.a" --language swift --out-dir "$OUT/swift"

cp "$OUT/swift/${NAME}FFI.h" "$OUT/headers/"
# модуль для Swift: имя совпадает с `import navcore_ffiFFI` в сгенерированном коде
cat > "$OUT/headers/module.modulemap" <<MAP
module ${NAME}FFI {
    header "${NAME}FFI.h"
    export *
}
MAP

xcodebuild -create-xcframework \
  -library "target/aarch64-apple-ios/release/lib${NAME}.a" -headers "$OUT/headers" \
  -library "target/aarch64-apple-ios-sim/release/lib${NAME}.a" -headers "$OUT/headers" \
  -output "$OUT/NavCoreFFI.xcframework"

echo "готово: $OUT/NavCoreFFI.xcframework, $OUT/swift/${NAME}.swift"
