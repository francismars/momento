"""On-device MiniLM sentence embeddings. No text sent for indexing."""
import hashlib
import threading
from functools import lru_cache
from collections import OrderedDict
import numpy as np
from .store import ROOT

BASE="https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/"
FOLDER=ROOT/"models"/"semantic"
FILES={"tokenizer.json":"da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
       "onnx/model_quantized.onnx":"afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"}
LOCK=threading.Lock()


def prepare():
    from urllib.request import urlopen
    for name,digest in FILES.items():
        path=FOLDER/name
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()==digest:
            continue
        with urlopen(BASE+name,timeout=60) as response:
            data=response.read(24000000)
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError("Semantic model checksum mismatch")
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".partial")
        tmp.write_bytes(data)
        tmp.replace(path)
    model.cache_clear()


@lru_cache(maxsize=1)
def model():
    try:
        from tokenizers import Tokenizer
        import onnxruntime as ort
        for name,digest in FILES.items():
            if hashlib.sha256((FOLDER/name).read_bytes()).hexdigest()!=digest:
                return None
        tokenizer=Tokenizer.from_file(str(FOLDER/"tokenizer.json"))
        tokenizer.no_padding()
        tokenizer.enable_truncation(max_length=180)
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=2
        return tokenizer,ort.InferenceSession(str(FOLDER/"onnx/model_quantized.onnx"),opts,providers=["CPUExecutionProvider"])
    except Exception:
        return None


def vector(text):
    if not text.strip():
        return None
    with LOCK:
        engine=model()
        if not engine:
            return None
        tokenizer,net=engine
        ids=np.asarray([tokenizer.encode(text[:3000]).ids],dtype=np.int64)
        inputs={"input_ids":ids,"attention_mask":np.ones_like(ids),"token_type_ids":np.zeros_like(ids)}
        out=net.run(None,{key.name:inputs[key.name] for key in net.get_inputs()})[0][0].mean(axis=0)
        return (out/max(np.linalg.norm(out),1e-8)).astype("<f4")


def signatures(row,meta):
    words=row["transcript"].split()
    parts=[row["title"]+" "+row["tags"]+" "+row["moments"]+" "+" ".join(words[:70])]
    parts.extend(" ".join(words[i:i+100]) for i in range(70,len(words),max(100,len(words)//8)))
    topics=" ".join(t.get("title","")+" "+t.get("summary","") for t in meta.get("live_mind",{}).get("topics",[]))
    parts.extend([topics," ".join(str(s.get("description","")) for s in meta.get("screenshots",[]))])
    return [v.astype("<f2").tobytes().hex() for v in map(vector,parts) if v is not None]


CACHE = OrderedDict()
CACHE_LOCK = threading.Lock()


def enrich_rows(rows,cancelled=lambda:False):
    from . import store
    from .catalog import _stamp
    if not model():
        return rows
    for entry in rows:
        if cancelled():
            return []
        folder=entry["folder"]
        try:
            key=(folder,_stamp(folder))
            with CACHE_LOCK:
                value=CACHE.get(key)
            if value is None:
                meta=store.read_json(folder/"meeting.json") if (folder/"meeting.json").exists() else {}
                value=signatures(dict(store.meeting_summary(folder,True),tags=entry.get("tags","")),meta)
                with CACHE_LOCK:
                    CACHE[key]=value
                    if len(CACHE)>1500:
                        CACHE.popitem(last=False)
            entry["_vectors"]=value
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return rows


def matrix(row):
    return np.array([np.frombuffer(bytes.fromhex(s),dtype="<f2") for s in row.get("_vectors",[])],dtype="f")


def rank(query,rows):
    q=vector(query)
    if q is None:
        return []
    matches=[]
    for row in rows:
        vecs=matrix(row)
        if vecs.size:
            score=float(np.max(vecs@q))
            if score>=.35:
                matches.append(dict(row,similarity=score))
    return sorted(matches,key=lambda r:-r["similarity"])


if __name__=="__main__":
    prepare()
    print("Semantic retrieval",float(vector("car repair")@vector("fixing a broken automobile")))

def block_vectors(folder, texts, persist, cancelled):
    """Reuse unchanged passage vectors. Only protected files can be written."""
    from . import vault
    import json
    path = folder / ".momento-vectors"
    old = {}
    if persist and path.is_file() and not path.is_symlink():
        try:
            if path.stat().st_size <= 16_000_000:
                payload = path.read_bytes()
                if payload.startswith(vault.MAGIC):
                    old = json.loads(vault._unprotect(payload))
                    if not isinstance(old, dict):
                        old = {}
        except Exception:
            old = {}
    updated = {}
    salt = FILES["onnx/model_quantized.onnx"] + FILES["tokenizer.json"]
    for text in texts:
        if cancelled():
            return
        key = hashlib.sha256((salt+text).encode()).hexdigest()
        vector_data = None
        try:
            raw = bytes.fromhex(old[key])
            if len(raw)==384*4:
                candidate=np.frombuffer(raw,dtype="<f4")
                if np.isfinite(candidate).all():
                    vector_data=candidate
        except (KeyError,ValueError,TypeError):
            pass
        if vector_data is None:
            vector_data=vector(text)
        if persist and vector_data is not None:
            updated[key]=vector_data.astype("<f4").tobytes().hex()
        yield vector_data
    if persist and updated!=old and not cancelled() and folder.is_dir() and len(updated)<=4800:
        try:
            vault.write_bytes(path,json.dumps(updated).encode(),protect=True)
        except Exception:
            # Search still works with a read-only recording or unavailable DPAPI.
            pass
