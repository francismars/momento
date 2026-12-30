"""Accelerated device and crash drills using temporary storage and synthetic samples."""
from pathlib import Path
import tempfile,subprocess,sys,wave,threading,os
from unittest.mock import patch
import numpy as np
from meetings import audio,store,history

def run(root):
    folder=store.new_meeting_dir("Long call")
    rate=audio.TARGET_RATE
    packet=np.sin(2*np.pi*330*np.arange(rate)/rate).astype("f")*.12
    barrier=threading.Barrier(2,timeout=60)
    class Stream:
        def __init__(self,*args):
            self.rate=rate
            self.count=0
        def start(self): pass
        def stop(self): pass
        def read(self):
            if self.count==7200:
                barrier.wait()
                raise OSError("simulated device disconnect")
            self.count+=1
            return packet
    with patch.object(audio,"CaptureStream",Stream),patch.object(audio.cspa,"microphone"),patch.object(audio,"meeting_target"):
        recorder=audio.MeetingRecorder(123,folder)
        recorder.start()
        assert recorder._stop.wait(150)
        recorder.stop()
        assert recorder.errors and "disconnect" in recorder.errors[0]
        for name in ("microphone","meeting","mixed"):
            with wave.open(str(folder/(name+".wav"))) as f:
                assert f.getnframes()==7200*rate
        print("7200 s x 2, abrupt device loss, WAV lengths OK",flush=True)
        assert max(map(len,recorder._tracks.values()))<=45
    for keep in (True,False):
        capture=store.new_meeting_dir("Crash")
        script="""import sys,os
from pathlib import Path
from meetings import store
p=Path(sys.argv[1])
store.write_json(p/'meeting.json',dict(schema=2,state='recording',keep_audio=sys.argv[2]=='True',live_captions=['[00:00] Lee: Test recovery']))
with (p/'mic.pcm').open('wb') as f:
    f.write(bytes(32001))
    f.flush()
    os.fsync(f.fileno())
os._exit(37)
"""
        child=subprocess.run([sys.executable,"-c",script,str(capture),str(keep)],env=dict(os.environ,MOMENTO_DATA=str(root)))
        assert child.returncode==37
        assert history.startup_recovery()
        assert (capture/"mixed.wav").exists()==keep
        assert not (capture/"mic.pcm").exists()
        assert "recovery" in store.read_text(capture/"transcript.txt")
        assert not history.startup_recovery()
        print("Crash recovery OK, replay",keep)

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        with patch.object(store,"MEETINGS_DIR",Path(d)/"captures"):
            run(Path(d))
