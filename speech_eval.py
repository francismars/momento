"""Evaluate short public speech excerpts in memory, without persisting audio."""
import io, wave, itertools, json, urllib.request as web
from collections import Counter
import numpy as np
from meetings.speakers import SpeakerTracker
from meetings.audio import resample_to_16k

def get(url,n=None):
    if n and "ed.ac.uk" in url:
        blocks=[]
        for start in range(0,n,900000):
            with web.urlopen(web.Request(url,headers={"Range":f"bytes={start}-{min(n,start+900000)-1}"}),timeout=30) as f:
                assert f.headers["Content-Range"].startswith(f"bytes {start}-")
                blocks.append(f.read())
        return b"".join(blocks)
    req=web.Request(url,headers={"Range":f"bytes=0-{n-1}"} if n else {})
    with web.urlopen(req,timeout=40) as response:
        return response.read(n or 4000000)

def audio(data):
    if data[20:22]==bytes([3,0]):
        rate=int.from_bytes(data[24:28],"little")
        assert int.from_bytes(data[22:24],"little")==1
        i=data.index(b"data")+4
        return resample_to_16k(np.frombuffer(data[i+4:i+4+int.from_bytes(data[i:i+4],"little")],dtype="<f4"),rate)
    with wave.open(io.BytesIO(data)) as f:
        assert f.getsampwidth()==2
        x=np.frombuffer(f.readframes(f.getnframes()),dtype="<i2").astype("f").reshape(-1,f.getnchannels()).mean(1)/32768
        return resample_to_16k(x,f.getframerate())

def score(name,url,labels,seconds):
    x=audio(get(url,seconds*32000+512))
    ref=[]
    for line in get(labels).decode().splitlines():
        p=line.split()
        if len(p)<8:continue
        start=float(p[3])
        ref.append((start,start+float(p[4]),p[7]))
    evaluate(name,x,ref)

def ami():
    # The first Snappy dictionary entry is EN2002b.Mix-Headset.wav.
    url="https://huggingface.co/datasets/diarizers-community/ami/resolve/main/ihm/test-00000-of-00003.parquet"
    data=get(url,14500000)
    assert data.startswith(b"PAR1") and data[38:42]==b"RIFF"
    pos=31
    buf=bytearray()
    while len(buf)<360*32000+48:
        tag=data[pos]
        pos+=1
        kind=tag&3
        if not kind:
            n=tag>>2
            if n>=60:
                k=n-59
                n=int.from_bytes(data[pos:pos+k],"little")
                pos+=k
            n+=1
            buf.extend(data[pos:pos+n])
            pos+=n
        else:
            width=1<<(kind-1)
            offset=int.from_bytes(data[pos:pos+width],"little")
            pos+=width
            n=(tag>>2)+1
            if kind==1:
                n=4+((tag>>2)&7)
                offset+=((tag>>5)<<8)
            assert 0<offset<=len(buf)
            left=len(buf)-offset
            buf.extend((buf[left:left+n]*((n+offset-1)//offset))[:n])
    ref=[]
    for line in get("https://raw.githubusercontent.com/BUTSpeechFIT/AMI-diarization-setup/main/only_words/rttms/test/EN2002b.rttm").decode().splitlines():
        p=line.split()
        ref.append((float(p[3]),float(p[3])+float(p[4]),p[7]))
    evaluate("AMI",audio(buf[4:48+360*32000]),ref)

def evaluate(name,x,ref):
    tracker=SpeakerTracker.for_capture("Meeting")
    pairs=Counter()
    stats=[]
    for i in range(0,len(x)-47999,48000):
        a,b=i/16000,(i+48000)/16000
        speakers=Counter()
        for start,end,who in ref:
            if start<b and end>a:
                speakers[who]+=min(b,end)-max(a,start)
        segment=x[i:i+48000]
        label=tracker.label(np.zeros_like(segment),segment)
        if speakers and max(speakers.values())>=1.5 and sum(speakers.values())-max(speakers.values())<.35:
            pairs[(speakers.most_common(1)[0][0],label)]+=1
            stats.append((speakers.most_common(1)[0][0],label))
    print(pairs,flush=True)
    people=sorted({i for i,j in pairs})
    guesses={j for i,j in pairs if j.startswith("Speaker")}
    best=max(sum(pairs[(s,l)] for s,l in zip(people,p)) for p in itertools.permutations(sorted(guesses)+[""]*max(0,len(people)-len(guesses)),len(people)))
    print(name,len(people),len(guesses),best,sum(pairs.values()),"majority",max(sum(v for (i,j),v in pairs.items() if i==s) for s in people),flush=True)

def interview():
    base="https://huggingface.co/"
    name="ATL_se0_ag1_f_01_1"
    folder=f"audiosegments/{name}_segments"
    files=json.loads(get(base+"api/datasets/zsayers/CORAAL/tree/main/"+folder))
    tracker=SpeakerTracker.for_capture("Interview")
    result=[]
    for item in sorted(files,key=lambda r:float(r["path"].split("_")[-2])):
        path=item["path"]
        if item["size"]<80000: continue
        x=audio(get(base+"datasets/zsayers/CORAAL/resolve/main/"+path))
        if len(x)<32000:continue
        x=x[:48000]
        result.append(tracker.label(np.zeros_like(x),x))
        if len(result)>=15: break
    print("CORAAL",len(result),Counter(result),flush=True)

if __name__=="__main__":
    base="https://huggingface.co/datasets/Rangasuthan/tamil-english-podcast-diarization/resolve/main/dataset/"
    ami()
    score("Podcast",base+"audio/podcast_01.wav",base+"rttm/podcast_01.rttm",480)
    interview()
