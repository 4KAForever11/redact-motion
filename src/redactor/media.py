import hashlib
import os
import tempfile
from fractions import Fraction
from pathlib import Path
import av
import numpy as np
from .core import render

def digest(path):
    with open(path,"rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def video(c):
    return next((v for v in c.streams.video if not v.disposition.attached_pic & v.disposition),None)

def index(path,progress=lambda *a:None):
    path=Path(path).resolve()
    pts=[]
    keys=[]
    with av.open(str(path)) as c:
        v=video(c)
        if v is None: raise ValueError("没有可用的视频流")
        if v.sample_aspect_ratio not in (None,1): raise ValueError("请先转为方形像素")
        tb=v.time_base
        for f in c.decode(v):
            if f.pts is None or (pts and f.pts<=pts[-1]):
                raise ValueError("展示时间戳缺失或不递增，请先修复视频")
            if f.is_corrupt or f.interlaced_frame or f.format.name not in ("yuv420p","yuvj420p","nv12") or f.color_trc in (16,18):
                raise ValueError("需要完整、逐行的 8 位 SDR 4:2:0 视频")
            info=(f.width,f.height,f.rotation)
            if f.rotation%90 or f.width%2 or f.height%2 or (pts and info!=first):
                raise ValueError("不支持此旋转角度、奇数尺寸或动态分辨率")
            if not pts: first=info
            if f.key_frame: keys.append(f.pts)
            pts.append(f.pts)
            progress("索引",len(pts),v.frames)
        if not pts or v.frames and v.frames!=len(pts): raise ValueError("视频为空或解码帧数不符")
        tail=f.duration or (v.duration and v.duration+pts[0]-pts[-1])
        if not tail or tail<=0: raise ValueError("无法确定末帧时长")
        w,h,rot=first
        if rot%180:w,h=h,w
        return dict(path=str(path),fingerprint=digest(path),width=w,height=h,rotation=rot,
            pts=pts,keys=keys,timeBase=[tb.numerator,tb.denominator],tail=tail,
            audio=[dict(codec=a.codec_context.name,rate=a.rate,start=a.start_time,base=str(a.time_base)) for a in c.streams.audio])

def pixels(f):
    return np.ascontiguousarray(np.rot90(f.to_ndarray(format="bgr24"),f.rotation//90))

def frames(m,start=0,end=None):
    with av.open(m["path"]) as c:
        v=video(c)
        pts=m["pts"]
        key=max((k for k in m["keys"] if k<=pts[start]),default=None)
        if start and key is not None: c.seek(key,stream=v)
        n=start
        for f in c.decode(v):
            if f.pts<pts[start]:continue
            if f.pts!=pts[n]:raise ValueError("定位失败，请重新打开源文件")
            yield pixels(f)
            n+=1
            if n==(end or len(pts)):return
        raise ValueError("视频提前结束")

def protect(target,source):
    p=Path(target)
    if p.resolve()==Path(source).resolve() or (p.exists() and p.samefile(source)):
        raise ValueError("不能覆盖原始文件")

def verify(path,m,audio,progress):
    tb=Fraction(*m["timeBase"])
    with av.open(str(path)) as c:
        v=c.streams.video[0]
        if len(c.streams)!=1+int(audio) or len(c.streams.audio)!=int(audio):
            raise ValueError("输出流清单异常")
        count=0
        for f in c.decode(v):
            if f.is_corrupt or (f.width,f.height,f.rotation)!=(m["width"],m["height"],0):
                raise ValueError("成片解码或方向异常")
            if abs(f.pts*f.time_base-(m["pts"][count]-m["pts"][0])*tb)>f.time_base:
                raise ValueError("成片时间戳不符")
            count+=1
            progress("校验",count,len(m["pts"]))
        if count!=len(m["pts"]):raise ValueError("成片帧数不符")

def export(m,tracks,target,audio=0,progress=lambda *a:None):
    protect(target,m["path"])
    if digest(m["path"])!=m["fingerprint"]:raise ValueError("源视频已改变")
    if not any(t["enabled"] for t in tracks):raise ValueError("请先添加有效遮挡")
    fd,tmp=tempfile.mkstemp(dir=Path(target).parent,suffix=".partial.mp4")
    os.close(fd)
    try:
        pts=m["pts"]
        tb=Fraction(*m["timeBase"])
        n=0
        with av.open(m["path"]) as src,av.open(tmp,"w",options={"movflags":"+faststart","movie_timescale":"1000000"}) as out:
            v=video(src)
            dst=out.add_stream("libx264",rate=v.average_rate or 30,options={"crf":"15","preset":"veryfast"})
            dst.width=m["width"]
            dst.height=m["height"]
            dst.pix_fmt="yuv420p"
            dst.codec_context.max_b_frames=0
            dst.time_base=dst.codec_context.time_base=tb
            streams=[v]
            a=None
            if audio>=0 and src.streams.audio:
                a=src.streams.audio[audio]
                streams.append(a)
                ao=out.add_stream_from_template(a)
                ao.metadata.clear()
            durations={p-pts[0]:q-p for p,q in zip(pts,pts[1:]+[pts[-1]+m["tail"]])}
            def mux(packets):
                for packet in packets:
                    packet.duration=durations[packet.pts]
                    out.mux(packet)
            for packet in src.demux(streams):
                if packet.stream==a:
                    if packet.dts is None:continue
                    offset=round(pts[0]*tb/packet.time_base)
                    packet.dts-=offset
                    packet.pts-=offset
                    packet.stream=ao
                    out.mux(packet)
                    continue
                for f in packet.decode():
                    if f.pts!=pts[n] or f.is_corrupt:raise ValueError("源视频帧不匹配")
                    data=render(pixels(f),tracks,n,pts)
                    vf=av.VideoFrame.from_ndarray(data,format="bgr24")
                    vf.pts=f.pts-pts[0]
                    vf.time_base=tb
                    mux(dst.encode(vf))
                    n+=1
                    progress("编码",n,len(pts))
            mux(dst.encode(None))
        if n!=len(pts):raise ValueError("源视频提前结束")
        verify(tmp,m,a is not None,progress)
        protect(target,m["path"])
        os.replace(tmp,target)
    finally:
        Path(tmp).unlink(missing_ok=True)
