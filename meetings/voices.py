"""Local WeSpeaker ResNet34 features. Model attribution and license in README."""
import hashlib
from functools import lru_cache
import numpy as np
from .store import ROOT

FILE = ROOT / "models" / "wespeaker.onnx"
URL = "https://huggingface.co/Alkd/speaker-embedding-onnx/resolve/edf8e8c67f02ad879326f49af2bd17d56612e88c/model.onnx"
DIGEST = "fe9ad5d8200b998ab627916b27e792f03f72b514867f8f60c79fff98fda6e395"


def prepare():
    if FILE.exists() and hashlib.sha256(FILE.read_bytes()).hexdigest() == DIGEST:
        return
    import urllib.request
    with urllib.request.urlopen(URL, timeout=90) as response:
        data = response.read(26542870)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Unexpected speaker model checksum")
    FILE.parent.mkdir(exist_ok=True)
    temp = FILE.with_suffix(".partial")
    temp.write_bytes(data)
    temp.replace(FILE)


@lru_cache(maxsize=1)
def model():
    if not FILE.exists():
        return None
    try:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        data = FILE.read_bytes()
        if hashlib.sha256(data).hexdigest() == DIGEST:
            return ort.InferenceSession(data, options, providers=["CPUExecutionProvider"])
    except Exception:
        return None


def mel(hz):
    return 1127 * np.log1p(hz / 700)


edges = np.linspace(mel(20), mel(8000), 82)
bins = mel(np.arange(257) * 16000 / 512)[:, None]
FILTERS = np.maximum(0, 1 - abs(bins - edges[1:-1]) / (edges[1] - edges[0])).astype("f")


def features(samples):
    frames = np.lib.stride_tricks.sliding_window_view(samples, 400)[::160] * 32768.0
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= .97 * frames[:, :-1]
    frames[:, 0] *= .03
    power = abs(np.fft.rfft(frames * np.hamming(400), 512)) ** 2
    banks = np.log(np.maximum(power.astype("f") @ FILTERS, np.finfo("f").eps))
    return (banks - banks.mean(axis=0))[None]


def embed(net, samples):
    x = features(samples[:96000])
    v = net.run(None, {net.get_inputs()[0].name: x})[0][0]
    return v / max(np.linalg.norm(v), 1e-8)


if __name__ == "__main__":
    prepare()
    print("WeSpeaker loaded", model() is not None)
