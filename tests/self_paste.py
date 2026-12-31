import sys,random
sys.path.insert(0,__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__)))); from bloodpill import Image as B, ImageChops as BC, ImageDraw as BD
from PIL import Image as P, ImageChops as PC, ImageDraw as PD
R=random.Random(int(sys.argv[1])); bad=0; n=int(sys.argv[2]); seen={}
for i in range(n):
  w,h=R.randrange(1,70),R.randrange(1,50); m=R.choice(['RGB','L','RGBA','P','LA','1','HSV'])
  d=R.randbytes((w+7)//8*h if m=='1' else w*h*len(m)); 
  at=(R.randrange(-20,40),R.choice([0,0,R.randrange(-20,40)])); r=[]; k=R.randrange(8); lm=R.randbytes(w*h); ink=R.randrange(256)
  def do(M,C,D):
    im=M.frombytes(m,(w,h),d); L=M.frombytes('L',(w,h),lm)
    if k==0: im.paste(im,at)
    elif k==1: im.paste(im,at,im)
    elif k==2: im.paste(im,at,L)
    elif k==3: im.paste(ink if len(m)==1 else (ink,)*len(m),at+(at[0]+w,at[1]+h),im)
    elif k==4: im.alpha_composite(im,(max(0,at[0]),max(0,at[1])))
    elif k==5: im.putalpha(im)
    elif k==6: im.paste(L,at,im)
    elif k==7: D.Draw(im).bitmap(at,im,fill=ink)
    return im
  for a in ((P,PC,PD),(B,BC,BD)):
    try: x=do(*a); r.append((x.mode,x.tobytes()))
    except Exception as e: r.append(type(e).__name__)
  if r[0]!=r[1]: bad+=1; seen[(k,m)]=(w,h,at,[x if isinstance(x,str) else x[0] for x in r])
print('self bad',bad,'of',n); [print(k,v) for k,v in sorted(seen.items())]
