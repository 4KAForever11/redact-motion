import uuid
import numpy as np

def track(kind,shape,xy,n,end):
    return dict(id=uuid.uuid4().hex,kind=kind,shape=shape,start=n,endExclusive=end,
        keys={str(n):xy},overrides={},enabled=True,locked=False,hidden=False,
        interpolation="linear",mode="solid",margin=6,feather=2,strength=18)

def geometry(t,n,pts):
    if t["start"]<=n<t["endExclusive"]:
        return np.array(next(iter(t["keys"].values())),float)

def render(frame,tracks,n,pts):
    out=frame.copy()
    for t in tracks:
        p=geometry(t,n,pts)
        if p is not None and t["enabled"]:
            (x,y),(r,b)=np.sort(p,axis=0).astype(int)
            out[max(y,0):max(b,0),max(x,0):max(r,0)]=0
    return out
