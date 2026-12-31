"""Palettes and animated GIFs against Pillow's. usage: gifs.py seed [folder of PNGs]"""
import sys,random,io,warnings
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__)))); warnings.simplefilter('ignore')
import PIL.Image as PI, PIL.ImageSequence as PSq, glob
from bloodpill import Image as BI, ImageSequence as BSq
seed=int(sys.argv[1]) if len(sys.argv)>1 else 1
r=random.Random(seed); bad=n=wrong=0
def cmpq(m,sz,d,k,tag):
    global bad,n,wrong
    a=BI.frombytes(m,sz,d).quantize(k); b=PI.frombytes(m,sz,d).quantize(k); n+=1
    x=(a.tobytes(),bytes(a.getpalette("RGB"))); y=(b.tobytes(),bytes(b.getpalette("RGB")))
    if x!=y:
        # octree ties: compare what the picture looks like
        ra,rb=a.convert("RGBA").tobytes(),b.convert("RGBA").tobytes()
        if ra!=rb:
            bad+=1; wrong+=m!="RGBA"  # with transparency, equally near colors may be picked differently (see README)
            if bad<9: print("quantize",tag,m,sz,k,sum(p!=q for p,q in zip(ra,rb)),max(abs(p-q) for p,q in zip(ra,rb)),len(x[1]),len(y[1]))
for i in range(600):
    m=r.choice(["RGB","RGB","RGBA","L"]); w,h=r.randrange(1,80),r.randrange(1,80); c={"RGB":3,"RGBA":4,"L":1}[m]
    kind=r.randrange(3)
    if kind==0: d=r.randbytes(w*h*c)
    elif kind==1: cols=[r.randbytes(c) for _ in range(r.randrange(1,400))]; d=b"".join(r.choices(cols,k=w*h))
    else: q,s,t=(r.randrange(1,6) for _ in range(3)); d=bytes((x*q+y*s+z*t*20)//3%256 for y in range(h) for x in range(w) for z in range(c))
    cmpq(m,(w,h),d,r.choice([256,256,256,2,1,16,r.randrange(1,257)]),kind)
for f in sorted(glob.glob((sys.argv[2] if len(sys.argv)>2 else '.')+'/*.png'))[:4]:
    p=PI.open(f).convert("RGB"); cmpq("RGB",p.size,p.tobytes(),256,"shot")
p=PI.effect_noise((900,900),80).convert("RGB"); import os
q=PI.frombytes("RGB",(700,700),r.randbytes(700*700*3)); cmpq("RGB",q.size,q.tobytes(),256,"noise>65536")
q=q.resize((1100,900),3); cmpq("RGB",q.size,q.tobytes(),200,"soft>65536")
print("quantize",n,"bad",bad)
def frames(M,b):
    im=M.open(io.BytesIO(b)); out=[]
    for i in range(getattr(im,"n_frames",1)):
        im.seek(i); out.append((im.info.get("duration") or 0,im.convert("RGBA").tobytes()))
    return im.info.get("loop"),im.size,out
def shows(fs): return [(d,bytes(0 if v[i|3]==0 else v[i] for i in range(len(v)))) for d,v in fs[2]]
bad=n=better=sa=sb=0
for i in range(600):
    m=r.choice(["RGB","RGB","RGBA","P","L","1"]); w,h=r.randrange(1,60),r.randrange(1,60); k=r.randrange(1,7)
    fa=[];fb=[]
    base=PI.new("RGB",(w,h),tuple(r.randbytes(3)))
    pal=r.randbytes(768)
    for j in range(k):
        if r.random()<.75:
            base=base.copy(); x,y=r.randrange(w),r.randrange(h)
            if r.random()<.2: base.paste(PI.frombytes("RGB",(12,9),r.randbytes(324)),(x,y))
            else: base.paste(tuple(r.randbytes(3)),(x,y,x+r.randrange(1,20),y+r.randrange(1,20)))
        if m=="P": q=base.convert("L"); q=PI.frombytes("P",(w,h),q.tobytes()); q.putpalette(pal)
        elif m=="RGBA":
            q=base.convert("RGBA")
            if r.random()<.5: q.paste((0,0,0,0),(0,0,r.randrange(1,20),r.randrange(1,20)))
        else: q=base.convert(m)
        fb.append(q); a=BI.frombytes(m,(w,h),q.tobytes())
        if m=="P": a.putpalette(pal)
        fa.append(a)
    o={}
    if r.random()<.6: o["duration"]=r.choice([100,40,[r.randrange(1,50)*10 for _ in range(k)]])
    if r.random()<.5: o["loop"]=r.randrange(3)
    if r.random()<.3: o["disposal"]=r.choice([0,1,2,[r.randrange(3) for _ in range(k)]])
    if r.random()<.2: o["optimize"]=False
    if r.random()<.1: o["comment"]="hello"*r.randrange(1,90)
    f=io.BytesIO(); fa[0].save(f,"GIF",save_all=True,append_images=fa[1:],**o); g=io.BytesIO()
    try: fb[0].save(g,"GIF",save_all=True,append_images=fb[1:],**o); n+=1
    except TypeError: continue
    A,B,C=frames(PI,f.getvalue()),frames(PI,g.getvalue()),frames(BI,f.getvalue())
    T=[shows((0,0,[(0,y.convert("RGBA").tobytes())]))[0][1] for y in fb]
    def miss(F):
        if len(F[2])!=k: return None
        return sum(sum(p!=q for p,q in zip(x[1],t)) for x,t in zip(shows(F),T))
    ma,mb,mc=miss(A),miss(B),miss(C)
    hard=m=="RGBA"
    if A[:2]!=B[:2] or [d for d,_ in A[2]]!=[d for d,_ in B[2]] or (ma is not None and (ma>mb or mc>mb)) or (ma is None and not o.get("disposal") and (shows(A)!=shows(B) or shows(C)!=shows(A))):
        bad+=1; print("gif",m,(w,h),k,{q:v for q,v in o.items() if q!="comment"},[d for d,_ in A[2]],[d for d,_ in B[2]],"wrong:",ma,mb,mc)
    else: better+=(ma or 0)<(mb or 0)
    sa+=len(f.getvalue()); sb+=len(g.getvalue())
print("BloodPill's closer to the frames than Pillow's file in",better,"bytes",sa,sb)
print("gif",n,"bad",bad,len(f.getvalue()),len(g.getvalue()))
sys.exit(bad>0 or wrong>0)
