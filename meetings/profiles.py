"""Opt-in local voice templates. No voice data belongs in capture metadata."""
import json
import numpy as np
from . import store


def path():
    return store.DATA_ROOT / "voice-profiles.dat"


def load():
    import win32crypt
    if not path().exists():
        return {}
    raw = win32crypt.CryptUnprotectData(path().read_bytes(), None, None, None, 1)[1]
    return {name:np.asarray(v,dtype="f") for name,v in json.loads(raw).items()}


def save(data):
    import win32crypt
    if not data:
        path().unlink(missing_ok=True)
        return
    payload = json.dumps({k:v.tolist() for k,v in data.items()},allow_nan=False).encode()
    encrypted = win32crypt.CryptProtectData(payload,"Momento voices",None,None,None,1)
    target = path()
    target.parent.mkdir(exist_ok=True,parents=True)
    temp = target.with_suffix(".tmp")
    temp.write_bytes(encrypted)
    temp.replace(target)


def enroll(name, vector):
    name = " ".join(name.split())
    if not name or len(name)>40 or any(c in name for c in ":[]<>"):
        raise ValueError("Use a short name without brackets or colons.")
    data = load()
    if name.casefold() in {k.casefold() for k in data}:
        raise ValueError("That name is already saved. Forget it first to replace it.")
    data[name] = vector
    save(data)


def match(vector, templates):
    scores = sorted(((float(vector @ v),name) for name,v in templates.items() if v.shape == vector.shape), reverse=True)
    if scores and scores[0][0] >= .68 and (len(scores)==1 or scores[0][0]-scores[1][0] >= .1):
        return scores[0][1]
    return ""
