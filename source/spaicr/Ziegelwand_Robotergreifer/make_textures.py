from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

ROOT=Path(__file__).parent
OUT=ROOT/'Texturen'
OUT.mkdir(exist_ok=True)
N=512

def noise(rng,n):
    a=rng.uniform(0,1,(n,n))
    return np.asarray(Image.fromarray((a*255).astype('uint8')).resize((N,N),Image.Resampling.BICUBIC),float)/255

for seed in range(10):
    rng=np.random.default_rng(550+seed)
    atlas=Image.new('RGB',(N*3,N*2))
    bump=Image.new('L',(N*3,N*2))
    for face in range(6):
        lo=noise(rng,5);mid=noise(rng,22);hi=noise(rng,100)
        fine=rng.normal(0,1,(N,N))
        yy,xx=np.mgrid[0:N,0:N]/(N-1)
        if face in (4,5):
            coat=np.clip((lo*.7+mid*.3-.20)*7,0,1)
        else:
            edge=np.maximum(np.exp(-yy*10),np.exp(-(1-yy)*20))
            coat=np.clip((lo*.62+mid*.38+edge*.30-.62)*9,0,1)
            coat=np.maximum(coat,np.clip((hi+lo*.3-1.02)*8,0,.5))
            if face in (0,1):coat=np.maximum(coat,np.clip((lo*.7+mid*.3-.32)*5,0,1))
        clay=np.array([133+seed%4*6,57+seed%3*3,39+seed%2*4])
        lime=np.array([179,176,163])
        shade=(lo-.5)*35+(mid-.5)*23+(hi-.5)*15+fine*4
        rgb=clay[None,None,:]*(1-coat[:,:,None])+lime[None,None,:]*coat[:,:,None]
        rgb+=shade[:,:,None]
        # Fine dark pores, mineral inclusions and scratches in old fired clay.
        pits=rng.random((N,N))>.993
        rgb[pits]*=.55
        scratches=(np.sin(xx*800+mid*8)> .997)&(mid>.55)
        rgb[scratches]+=18
        rgb=np.uint8(np.clip(rgb,0,255))
        h=np.uint8(np.clip(128+(mid-.5)*40+(hi-.5)*40+fine*11+coat*28,0,255))
        tile=Image.fromarray(rgb)
        atlas.paste(tile,((face%3)*N,(face//3)*N))
        bump.paste(Image.fromarray(h),((face%3)*N,(face//3)*N))
    atlas.save(OUT/f'Ziegel_{seed:02d}.jpg',quality=94)
    bump.save(OUT/f'Ziegel_{seed:02d}_Relief.jpg',quality=90)
print('20 Ziegeltexturen erstellt',flush=True)
