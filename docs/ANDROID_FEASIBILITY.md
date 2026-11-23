# Android foundation audit

## Gallery

Inspected [Gallery main at eb832659e79c42629cee202b103717c91adf51b4](https://github.com/google-ai-edge/gallery/tree/eb832659e79c42629cee202b103717c91adf51b4).
It uses Apache 2.0, Kotlin/Compose, Gradle 9.2.1, Android compile/target API 37, minimum API 31
and LiteRT-LM Android 0.18.1. The model list, import dialog, download worker and stored benchmark
results are useful design references. LiteRT-LM packages such as `.litertlm` and the older
MediaPipe `.task` format use separate runtimes and packaging from the GGUF files in Knights.
The application Gradle file does not itself establish an ABI or GPU guarantee for a particular
LiteRT AAR. ARM64 alone is insufficient to establish runtime compatibility. Android 10 and 11
are below the observed APK minimum. No root is required for the application design.

[PR #647](https://github.com/google-ai-edge/gallery/pull/647) was open and unmerged at head
`3a5893c2f524281fbdf7875a701f04204e6708b2`. It proposes a Compose control screen, state manager,
NanoHTTPD and an Android foreground service around the already loaded LiteRT-LM model. The PR
describes OpenAI-style chat, SSE, health and model discovery. Its public example lacks a
bearer token. Require explicit network opt-in and independently verify auth before using any
similar LAN design. Upstream author test claims describe their environment.

Reuse ideas from Gallery's model grouping, progress indicators, persistent benchmark outcomes,
and separation of service state from UI. The Termux Auto-Tune feature uses these ideas with
the existing benchmark and GGUF runtime. No Gallery source was added.

## PocketLLM

Inspected [PocketLLM at 75d7d7fd57ba4f55459697391573fe3a8f626edc](https://github.com/Kimi-syl/PocketLLM/tree/75d7d7fd57ba4f55459697391573fe3a8f626edc).
A separate filtered reference clone fetched the commit. Full checkout disconnected during blob transfer.
Pinned Gradle, manifest, licensing, CMake, model repository and README files were inspected
through GitHub source. Its app declares minSdk 26, target SDK 35, ARM64 and x86_64 Gradle ABI
targets, Gradle 8.10.2, Java 17, CMake 3.22.1 and NDK. The primary Android ARM64 build uses
JNI around llama.cpp with baseline and optimized dispatch. Model repository and UI support
GGUF downloads and import. API server exposes OpenAI-style paths, and app-private keys and
foreground service lifecycle are useful references.

The project-authored code is MIT according to its LICENSE. Its separate third-party notices
include GPL/LGPL binaries and assets with other terms. Reusing specific MIT files would require
their notice and a dependency review. Knights borrows design ideas only. Its isolated app uses
a separately built CPU-only upstream llama-server and excludes the optional Vulkan shims, PRoot
bundle, third-party assets, agent features and model weights. Qwen2.5 3B carries the Qwen Research
License. Review publisher terms before any redistribution.

## Build outcome and recommendation

This Mac has an ARM64 JDK 27.0.1.1 but the Android SDK, NDK, adb and compatible Gradle/JDK build
environment were not found. Gallery and the isolated APK could not be assembled in the local
toolchain. The native build stopped immediately because `ANDROID_NDK_HOME` is unset.
APK output and device inference results are pending. See [Android app instructions](../android-app/README.md)
for the reproducible source layout and remaining test steps.

Gallery is the stronger UI reference. A CPU llama.cpp Android backend is a better match for
the Realme experiment because it accepts the prepared GGUF files and can target API 29.
The app starts with device information, validated download/import, explicit start/stop,
private key storage, loopback or opted-in LAN binding, and memory/address display. Native
lifecycle, monitoring sync, APK install, phone compatibility and performance remain open.
Keep Termux as the first hardware-test path.
