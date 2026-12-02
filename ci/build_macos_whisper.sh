#!/usr/bin/env bash
# 在發行者 macOS 原生 runner 建置，不要求終端使用者安裝編譯器。
set -euo pipefail
[[ "$(uname -s)" == Darwin ]]
arch="$(uname -m)"
[[ "$arch" == arm64 || "$arch" == x86_64 ]]
stage="$1"
mkdir -p "$stage"
stage="$(cd "$stage" && pwd)"
temp="$(mktemp -d)"
trap 'rm -rf "$temp"' EXIT
src="$temp/whisper.cpp"

git clone --depth 1 --branch v1.8.4 https://github.com/ggml-org/whisper.cpp.git "$src"
commit="$(git -C "$src" rev-parse HEAD)"
# 官方 v1.8.4 release 的 commit 前綴，避免標籤無預警移動。
[[ "$commit" == 9386f23* ]]

# 靜態連結 whisper/ggml 自身；仍使用 macOS 系統函式庫。
# 不使用 runner 專屬 CPU 指令、Homebrew libomp 或 GPU/Metal/CoreML。
cmake -S "$src" -B "$temp/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_OSX_ARCHITECTURES="$arch" \
  -DCMAKE_OSX_DEPLOYMENT_TARGET=13.0 \
  -DBUILD_SHARED_LIBS=OFF \
  -DGGML_BACKEND_DL=OFF -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF \
  -DGGML_BLAS=OFF -DGGML_CCACHE=OFF -DGGML_METAL=OFF \
  -DWHISPER_COREML=OFF -DWHISPER_BUILD_TESTS=OFF \
  -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_SERVER=OFF
cmake --build "$temp/build" --config Release --target whisper-cli --parallel 3
install -m 755 "$temp/build/bin/whisper-cli" "$stage/whisper-cli"

# 原生 executable 與動態依賴檢查；不能依賴 Homebrew 或 build 路徑。
[[ "$(lipo -archs "$stage/whisper-cli")" == "$arch" ]]
otool -L "$stage/whisper-cli" | tee "$stage/linked-libraries.txt"
if otool -L "$stage/whisper-cli" | tail -n +2 | awk '{print $1}' | grep -Ev '^(/usr/lib/|/System/Library/)'; then
  echo 'Unexpected non-system dylib dependency' >&2
  exit 1
fi
codesign --force --sign - "$stage/whisper-cli"
codesign --verify --strict "$stage/whisper-cli"

"$stage/whisper-cli" --help >"$stage/help.txt" 2>&1
for flag in --no-gpu --output-json-full --vad-model --no-fallback --no-speech-thold --logprob-thold --split-on-word --suppress-nst; do
  grep -q -- "$flag" "$stage/help.txt"
done
mkdir -p "$stage/licenses"
cp "$src/LICENSE" "$stage/licenses/LICENSE-whisper.cpp.txt"
if [[ -f "$src/ggml/LICENSE" ]]; then
  cp "$src/ggml/LICENSE" "$stage/licenses/LICENSE-ggml.txt"
fi
if [[ -d "$src/licenses" ]]; then
  cp -R "$src/licenses" "$stage/licenses/upstream"
fi
printf 'whisper.cpp v1.8.4\nSource: https://github.com/ggml-org/whisper.cpp\nCommit: %s\nmacOS %s CPU build (MIT)\n' "$commit" "$arch" > "$stage/licenses/BUILD-NOTICE.txt"

# 只供 CI 驗收，模型與示例音訊不隨 Release 打包。
mkdir -p "$stage/fixtures"
cp "$src/samples/jfk.wav" "$stage/fixtures/audio.wav"
curl --fail --location --retry 3 --connect-timeout 20 --max-time 600 \
  'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.bin' \
  -o "$stage/fixtures/ggml-tiny.bin"
printf 'bd577a113a864445d4c299885e0cb97d4ba92b5f  ggml-tiny.bin\n' | (cd "$stage/fixtures" && shasum -a 1 -c -)
# 與 subtitle.py 使用同一個官方 Silero v5.1.2 模型，固定至已知 commit。
# 舊的 ggml-org/silero-vad repo URL 並不是本模型的目前來源。
echo 'Downloading verified Silero VAD v5.1.2 fixture...'
curl --fail --show-error --location --retry 3 --retry-all-errors --connect-timeout 20 --max-time 120 \
  'https://huggingface.co/ggml-org/silero-v5.1.2/resolve/60cbe3094451f5bb86ecd0307c814356da24cdf6/ggml-silero-v5.1.2.bin' \
  -o "$stage/fixtures/ggml-silero-v5.1.2.bin"
printf '29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf  ggml-silero-v5.1.2.bin\n' | (cd "$stage/fixtures" && shasum -a 256 -c -)
