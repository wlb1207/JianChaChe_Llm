"""Refresh 4A visual-review sheets from the currently staged files. No editing of the input renders."""
from pathlib import Path
import os
from PIL import Image,ImageDraw,ImageFont
from guard import WORK,OUT,AUDIT,load
from evidence import FIG
def paste(canvas,src,box):
    if isinstance(src,Image.Image):im=src
    else:
        with Image.open(src) as fh:im=fh.convert('RGB')
    x,y,w,h=box
    im.thumbnail((w,h),Image.Resampling.LANCZOS)
    canvas.paste(im,(x+(w-im.width)//2,y+(h-im.height)//2))
def grid(name,files,cols,unit):
    w,h=unit
    canvas=Image.new('RGB',(cols*w,((len(files)+cols-1)//cols)*h),'white')
    for i,p in enumerate(files):paste(canvas,p,((i%cols)*w+5,(i//cols)*h+5,w-10,h-10))
    canvas.save(WORK/name)
def overview():
    c=Image.new('RGB',(1680,1850),'white')
    d=ImageDraw.Draw(c)
    zh=ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/'simsun.ttc'),31)
    en=ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/'timesbd.ttf'),31)
    def head(x,y,right,num,title):
        d.line((x,y,right,y),fill='#0F4D92',width=3)
        d.text((x,y+32),num,font=en,anchor='lm',fill='#0F4D92')
        d.text((x+148,y+32),title,font=zh,anchor='lm',fill='#000000')
    def photo(name,box):paste(c,AUDIT/'zoom'/(name+'.png'),box)
    head(40,24,558,'5-1 (a)','零值置信区间')
    head(588,24,1083,'5-1 (b)','协同改善')
    head(1113,24,1640,'5-3 (a2)','同值标注')
    photo('01_Wilson_0',(42,92,514,518))
    photo('01b_PI_GP',(590,92,490,518))
    photo('04_N03_shared',(1116,92,520,518))
    head(40,642,817,'5-5 (a)','左塔顶原图')
    head(863,642,1640,'5-5 (a)','左塔顶成图')
    photo('03a_B08_source',(42,711,775,496))
    photo('03b_B08_print',(865,711,772,496))
    head(40,1248,817,'5-4 (a2)','末段与最低值')
    head(863,1248,1640,'5-5 (b)','腹杆分区')
    photo('02_N05_terminal',(40,1322,777,490))
    photo('05_B07_web',(865,1322,772,490))
    c.save(WORK/'zoom_review.png')
def create():
    assert WORK.exists() and not (OUT/'SHA256SUMS_LF').exists()
    grid('contact.png',[WORK/'preview'/(n+'.png') for n in FIG.values()],3,(520,590))
    grid('grey-review.png',[WORK/('gray'+k+'.png') for k in FIG],3,(490,650))
    files=sorted((WORK/'sheet_views').glob('*.png'))
    for i in range(3):grid('views'+str(i)+'.png',files[12*i:12*i+12],2,(885,180))
    with Image.open(files[17]) as f:
        f.thumbnail((1510,440),Image.Resampling.LANCZOS)
        f.save(WORK/'front_sheet_sample.png')
    for k in ('P51A','P52B','P53B','P54C'):
        with Image.open(WORK/'native'/(k+'.png')) as im:
            im=im.convert('RGB')
            im.thumbnail((1040,800),Image.Resampling.LANCZOS)
            im.save(WORK/(k+'_review.png'))
    for name,code,box in [
            ('buck','54',(3190,935,4070,1305)),('ticks','51',(259,978,1210,1364)),
            ('wilson','51',(3545,945,4220,1502)),('turn','53',(1350,2040,3030,2920)),
            ('joint','55',(92,1270,2128,2175)),('joint_fixed','55',(2430,1265,4185,2180)),
            ('gap','55',(718,4120,1750,4735)),('b07_prev','55',(60,2600,4220,3620))]:
        with Image.open(OUT/(FIG[code]+'.png')) as f:
            clip=f.crop(box)
            if name=='b07_prev':clip.thumbnail((1770,465),Image.Resampling.LANCZOS)
            clip.save(WORK/(name+'.png'))
    overview()
if __name__=='__main__':create()
