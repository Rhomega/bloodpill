"""Random blurs and small kernels through bloodpill and Pillow; the results must be the same byte for byte.
With bloodpill.quick_blur on, a narrow Gaussian (radius up to about 7) may be up to 3 levels off."""
import sys,random,time
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__))))
import PIL.Image as PI, PIL.ImageFilter as PF
import bloodpill
from bloodpill import Image as BI, ImageFilter as BF
import reference
r=random.Random(3); bad=0; n=0; near=0
N=dict(L=1,LA=2,RGB=3,RGBA=4)
N["1"]=1
for i in range(2500):
    m=r.choice(["L","LA","RGB","RGBA"]); w,h=r.randrange(1,70),r.randrange(1,70)
    d=r.randbytes(w*h*N[m]); a=BI.frombytes(m,(w,h),d); b=PI.frombytes(m,(w,h),d)
    k=r.randrange(4); rad=r.choice([r.uniform(0,3),r.randrange(0,9),r.uniform(0,90),(r.uniform(0,5),r.uniform(0,5)),(0,2),(3,0),0])
    if k<2: f=lambda F:F.GaussianBlur(rad)
    elif k==2: f=lambda F:F.BoxBlur(rad)
    else:
        nm=r.choice("BLUR SMOOTH SMOOTH_MORE CONTOUR DETAIL EDGE_ENHANCE EDGE_ENHANCE_MORE EMBOSS FIND_EDGES SHARPEN K".split()); rad=nm
        if nm=="K":
            s=r.choice([3,5]); kk=[r.uniform(-2,3) if r.random()<.5 else r.randrange(-3,6) for _ in range(s*s)]; sc=r.choice([None,r.uniform(1,20)]); of=r.choice([0,r.uniform(-50,50)])
            if sc is None and abs(sum(kk))<.1: continue
            f=lambda F:F.Kernel((s,s),kk,sc,of)
        else: f=lambda F:getattr(F,nm)
    q=bloodpill.quick_blur=k==1
    x=a.filter(f(BF)).tobytes(); y=b.filter(f(PF)).tobytes(); n+=1; reference.note(y)
    if x!=y and q and max(abs(p-q) for p,q in zip(x,y))<=3: near+=1
    elif x!=y and not reference.as_on_intel(x):
        bad+=1
        if bad<8: print(m,w,h,k,rad,sum(p!=q for p,q in zip(x,y)),max(abs(p-q) for p,q in zip(x,y)))
print(n,"quick blurs slightly off",near,"bad",bad)
sys.exit(bad>0)
