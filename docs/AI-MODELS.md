# Local models

| Task | Engine | Degraded behavior |
| --- | --- | --- |
| Draft and final speech | OpenVINO Whisper small and medium INT8 | CPU fallback requires its own cached faster-whisper weights offline |
| Speaker estimates | WeSpeaker ONNX | Basic estimates can merge or split voices |
| Meaning search | Quantized MiniLM L6 v2 on CPU | Use text search if unavailable |
| Notes and screen reasoning | Ollama qwen3.5:9b with optional qwen3.5:2b for live work | Text excerpts and OCR remain useful without generation |

Run Setup-Desktop.cmd with internet access to obtain the default speech models. `python -m meetings.voices` and `python -m meetings.semantic` repair optional downloads in the activated environment. For Ollama, pull the exact model names above separately. Check [notices](../NOTICE.md) before redistributing models. The Windows build does not bundle weights.

Treat screen descriptions as interpretations. Compare them with actual frames and captions. Do not use face appearance to assign speakers. See [benchmarks](BENCHMARKS.md) for measured limitations.
