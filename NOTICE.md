# Momento Desktop

Copyright Momento contributors. The original source and artwork are licensed under GPL-3.0-only. See LICENSE. No warranty is provided. Third-party components retain their own licenses. The distribution contains project files. Setup obtains dependencies separately.

## Dependency inventory

- PySide6 (LGPLv3 or GPLv2 or GPLv3), pynput (LGPLv3), pywin32 (PSF), NumPy (BSD and bundled notices), Pillow (MIT-CMU).
- windows-capture, faster-whisper, winocr and ONNX Runtime (MIT), capture-system-or-process-audio (MIT or Apache 2.0).
- OpenVINO, OpenVINO GenAI, OpenVINO Tokenizers, Hugging Face Hub and tokenizers (Apache 2.0).
- imageio-ffmpeg may supply a separate FFmpeg binary. Consult its distribution notices for the build in use.
- Setup downloads Whisper models, [MiniLM](https://huggingface.co/Xenova/all-MiniLM-L6-v2) and the [Alkd export](https://huggingface.co/Alkd/speaker-embedding-onnx) of [pyannote WeSpeaker ResNet34](https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) for the unmodified WeSpeaker export. Ollama and Qwen weights are optional external installations. Review the respective model cards before redistributing weights.

The direct package inventory uses installed metadata. See requirements-meetings.txt for versions and the installed distributions for complete terms. Benchmark recordings are excluded.
