"""One-time setup. Existing files are kept."""
from .transcribe import ensure_model, _model_ready
from .store import ROOT
from .audio import ffmpeg_path


def sample():
    path = ROOT / "models" / "bench-speech.wav"
    if path.exists():
        return
    from win32com.client import Dispatch
    path.parent.mkdir(parents=True, exist_ok=True)
    voice = Dispatch("SAPI.SpVoice")
    stream = Dispatch("SAPI.SpFileStream")
    stream.Open(str(path), 3, False)
    try:
        voice.AudioOutputStream = stream
        voice.Speak("We agreed on Monday for the release. Sam will send the draft on Thursday. Please review the agenda before our next meeting.")
    finally:
        stream.Close()


if __name__ == "__main__":
    if not ffmpeg_path():
        raise RuntimeError("FFmpeg unavailable.")
    for live in (True, False):
        print("Checking Whisper", "Small" if live else "Medium", flush=True)
        if not _model_ready(ensure_model(live)):
            raise RuntimeError("Incomplete model download. Run setup again.")
    from .voices import prepare
    try:
        prepare()
    except Exception as error:
        print("Using basic speaker estimates.", type(error).__name__)
    try:
        from .semantic import prepare as install_search
        install_search()
    except Exception as error:
        print("Using text search.",type(error).__name__)
    sample()
