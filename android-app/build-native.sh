#!/usr/bin/env bash
# Cross-build a CPU-only upstream llama-server for the isolated Android project.
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to a supported Android NDK}"
: "${LLAMA_CPP_SOURCE:?Set LLAMA_CPP_SOURCE to an independently reviewed llama.cpp checkout}"
cmake -S "$LLAMA_CPP_SOURCE" -B native-build \
  -DCMAKE_TOOLCHAIN_FILE="$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-29 -DANDROID_STL=c++_static \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
  -DGGML_VULKAN=OFF -DGGML_OPENCL=OFF -DGGML_OPENMP=OFF -DLLAMA_OPENSSL=OFF \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=ON
cmake --build native-build --target llama-server -j 4
install -m 755 native-build/bin/llama-server app/src/main/jniLibs/arm64-v8a/libjunkyard_llama.so
git -C "$LLAMA_CPP_SOURCE" rev-parse HEAD
