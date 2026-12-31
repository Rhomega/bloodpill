"""Lossy WebP: size, header, alpha and quality against Pillow's (libwebp). usage: webp.py seed rounds"""
import sys,io,random,math,time
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__))))
import numpy as np
from PIL import Image as PI, ImageFilter as PF
from bloodpill import Image as BI
r=random.Random(int(sys.argv[1])); bad=0; worst=9; tot=[0,0]
def psnr(a,b): d=a.astype(int)-b.astype(int); return 10*math.log10(65025/max(1e-3,(d*d).mean()))
for i in range(int(sys.argv[2])):
    w,h=r.randrange(1,150),r.randrange(1,150); m=r.choice(["RGB","RGB","RGBA","L","LA","P"]); c={"RGB":3,"RGBA":4,"L":1,"LA":2,"P":1}[m]
    k=r.randrange(4)
    if k==0: d=r.randbytes(w*h*c)
    elif k==1: d=r.randbytes(c)*(w*h)
    elif k==2: a,b,e=(r.randrange(1,7) for _ in range(3)); d=bytes((x*a+y*b+z*e*30)//3%256 for y in range(h) for x in range(w) for z in range(c))
    else: d=PI.frombytes("L" if c<3 else "RGB",(w,h),r.randbytes(w*h*(1 if c<3 else 3))).filter(PF.GaussianBlur(3)).convert(m if m!="P" else "L").tobytes()
    q=r.choice([0,1,10,50,80,95,100,r.randrange(101)])
    o=BI.frombytes(m,(w,h),d); p=PI.frombytes(m,(w,h),d)
    if m=="P": pal=r.randbytes(768); o.putpalette(pal); p.putpalette(pal)
    f=io.BytesIO(); o.save(f,"WEBP",quality=q); g=io.BytesIO(); p.save(g,"WEBP",quality=q,exact=True)
    A,B=PI.open(f),PI.open(g); T=p.convert(B.mode)
    if (A.mode,A.size)!=(B.mode,B.size): bad+=1; print("header",m,w,h,A.mode,B.mode); continue
    t=np.asarray(T); a=np.asarray(A); b=np.asarray(B)
    if A.mode=="RGBA" and (a[...,3]!=t[...,3]).any(): bad+=1; print("alpha",m,w,h)
    gray=lambda x: np.asarray(PI.fromarray(x[...,:3]).convert("L"))
    pa,pb=psnr(gray(a),gray(t)),psnr(gray(b),gray(t)); tot[0]+=len(f.getvalue()); tot[1]+=len(g.getvalue())
    if pa<pb-3 and pa<45 and q>=30: bad+=1; print("quality",m,k,w,h,q,round(pa,1),round(pb,1),len(f.getvalue()),len(g.getvalue()))
    s=np.frombuffer(BI.open(io.BytesIO(f.getvalue())).tobytes(),np.uint8).reshape(a.shape)
    if np.abs(s.astype(int)-a.astype(int)).max()>2: bad+=1; print("our reader",m,w,h,np.abs(s.astype(int)-a.astype(int)).max())
print("bad",bad,"bytes",tot)
sys.exit(bad>0)
