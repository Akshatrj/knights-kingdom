# Junkyard Edge Android app feasibility module

Isolated Java Android project, ARM64, API 29 minimum, API 35 compile/target. Uses the same
pinned GGUF manifest as the Termux profile, Android’s file picker, background transfer and
size/header/SHA256 checking. Model files and the random API key live in private app storage.

The native service is designed to run the packaged CPU-only Android llama-server. The app
requires the binary built below for inference. It starts on localhost, checks missing and
wrong keys return 401 and the correct key returns 200, then optionally rebinds to Wi-Fi.
It uses the standard llama.cpp API on port 8081. For Mac USB access use
`adb forward tcp:8081 tcp:8081` and set `LLM_KEYFILE` to the corresponding private key file.
LAN traffic uses HTTP and should be limited to trusted networks.

## Build preparation

Install JDK 17, Gradle 8.11.1, Android SDK Platform 35, NDK and CMake. Set
`ANDROID_HOME`, `ANDROID_NDK_HOME` and `LLAMA_CPP_SOURCE` to their local paths.
Pin and audit the llama.cpp checkout used by `build-native.sh` and retain its MIT notice
if redistributing a binary.

```bash
cd android-app
bash build-native.sh
gradle :app:assembleDebug
```

Expected build product: `app/build/outputs/apk/debug/app-debug.apk`. The shell script and
Java source are build preparation. Native cross-compilation, APK assembly, execution
from the packaged native directory, foreground service behavior, authenticated API access,
generation, live speed/receipt sync and comparing thread configurations all need verification.
First establish an API 29/30 ARM64 build and smoke test, then wire native metrics and tuning.
An installable, tested native demo still requires roughly 1–3 focused days once the toolchain
and phone are available, depending on native packaging and device behavior.

See [the upstream audit](../docs/ANDROID_FEASIBILITY.md).
