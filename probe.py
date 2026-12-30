"""环境探测：确认语音栈、麦克风端点、模型文件是否就位。只读，不改任何东西。

    %LOCALAPPDATA%\\Jarvis\\venv\\Scripts\\python.exe probe.py
"""
import os
import pathlib
import sys

import sounddevice as sd
import sherpa_onnx

print("python", sys.version.split()[0])
print("sherpa", getattr(sherpa_onnx, "__version__", "?"))

print("--- 输入设备（标出 USB AUDIO）---")
for i, d in enumerate(sd.query_devices()):
    if d["max_input_channels"] > 0:
        name = d["name"]
        mark = "  <== USB AUDIO" if "usb audio" in name.lower() else ""
        print(f"{i:>3} api={d['hostapi']} {name[:52]} sr={int(d['default_samplerate'])}{mark}")
print("default in/out:", sd.default.device)

try:
    from livekit import rtc  # noqa: F401

    print("livekit AEC: OK")
except Exception as exc:  # noqa: BLE001
    print("livekit AEC:", type(exc).__name__, exc)

models = pathlib.Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "models"
for rel in [
    "silero_vad.onnx",
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/model.int8.onnx",
    "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/tokens.txt",
    "matcha-icefall-zh-en/model-steps-3.onnx",
    "vocos-16khz-univ.onnx",
]:
    print("OK  " if (models / rel).exists() else "MISS", rel)

print("freefall 仓库:", pathlib.Path(os.environ["LOCALAPPDATA"]) / "Doubao" / "User Data" / "Default" / ".doubao" / "agent_mode" / "workspace" / "repos" / "freefall-windows")
