"""Compare live and final recognition on synthetic speech only."""
import os
import re
import tempfile
import time
from pathlib import Path


def errors(expected, actual):
    words=lambda s:re.findall(r"\w+",s.casefold())
    reference=words(expected)
    result=words(actual)
    row=list(range(len(result)+1))
    for i,word in enumerate(reference,1):
        next_row=[i]
        for j,token in enumerate(result,1):
            next_row.append(min(row[j]+1,next_row[-1]+1,row[j-1]+(word!=token)))
        row=next_row
    return row[-1],len(reference)


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(MOMENTO_DATA=tmp,HF_HUB_OFFLINE="1")
        from win32com.client import Dispatch
        from meetings import audio,transcribe
        reference="We agreed on Monday for the release. Sam will send the draft on Thursday. Please review the agenda before our next meeting."
        voice=Dispatch("SAPI.SpVoice")
        stream=Dispatch("SAPI.SpFileStream")
        stream.Format.Type=18
        path=Path(tmp)/"trial.wav"
        stream.Open(str(path),3,False)
        try:
            voice.AudioOutputStream=stream
            voice.Speak(reference)
        finally:
            stream.Close()
        samples,rate=audio.read_wav(path)
        assert rate==16000
        for live in (True,False):
            start=time.monotonic()
            text,_=transcribe.transcribe_detailed(samples,"en",live)
            print("Live" if live else "Final",transcribe.active_model(),errors(reference,text),
                  "errors/words",round(time.monotonic()-start,2),"seconds",flush=True)
