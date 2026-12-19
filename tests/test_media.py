import av
import numpy as np
import pytest
from redactor.core import track,render
from redactor.media import digest,index,export,frames

def sample(path,count=12,rate=60,audio=True):
    with av.open(str(path),"w") as out:
        v=out.add_stream("libx264",rate=rate)
        v.width,v.height=160,96
        if audio:a=out.add_stream("aac",rate=48000)
        for n in range(count):
            frame=np.full((96,160,3),210,np.uint8)
            frame[:,n%160]=0
            out.mux(v.encode(av.VideoFrame.from_ndarray(frame,format="bgr24")))
            if audio:
                af=av.AudioFrame.from_ndarray(np.zeros((2,800),np.float32),format="fltp",layout="stereo")
                af.sample_rate=48000
                out.mux(a.encode(af))
        out.mux(v.encode(None))
        if audio:out.mux(a.encode(None))
    return path

def test_roundtrip(tmp_path):
    source=sample(tmp_path/"测试 (1).mp4")
    m=index(source)
    t=track("custom","rect",[[10,10],[70,60]],2,7)
    dst=tmp_path/"成片.mp4"
    export(m,[t],dst)
    result=list(frames(index(dst)))
    assert len(result)==12
    assert [n for n,f in enumerate(result) if f[30,30].max()<30]==list(range(2,7))
    assert digest(source)==m["fingerprint"]
    with pytest.raises(ValueError):export(m,[t],source)
    assert index(dst)["audio"][0]["codec"]=="aac"

def test_solid():
    t=track("custom","rect",[[20,10],[70,70]],0,1)
    for x in (0,255):
        assert render(np.full((80,80,3),x,np.uint8),[t],0,[0])[30,40].max()<30
