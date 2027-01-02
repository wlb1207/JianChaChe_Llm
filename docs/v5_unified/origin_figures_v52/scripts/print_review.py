"""Independent PDFium render and spatial comparison with final 600 dpi raster companions."""
from pathlib import Path
import json,math,sys
import numpy as np
from PIL import Image,ImageFilter
import pypdfium2 as pdfium
from importlib.metadata import version
from evidence import OUT,FIG,AUDIT,WORK
from guard import sha,jwrite,load,layoutfile
from panels import PAGES,INKS
def compare(a,b):
    # One-point neighborhood compensates for distinct antialiasing kernels.
    assert a.size==b.size
    aa=np.asarray(a)
    bb=np.asarray(b)
    def one(x,im):
        other=np.asarray(im.filter(ImageFilter.MinFilter(7)))
        ink=(x<200)
        uncovered=np.logical_and(ink,other>238)
        return round(1-np.count_nonzero(uncovered)/np.count_nonzero(ink),8)
    return [one(aa,b),one(bb,a)]
def review(write=True):
    reports={}
    for code,name in FIG.items():
        pdf=OUT/(name+'.pdf')
        png=OUT/(name+'.png')
        layout=load(layoutfile(name))
        doc=pdfium.PdfDocument(pdf)
        page=doc[0]
        assert max(abs(a-b) for a,b in zip(page.get_size(),layout['dimensions_pt']))<.001
        bm=page.render(scale=300/72,grayscale=True)
        gray=bm.to_pil().convert('L').copy()
        bm.close()
        page.close()
        doc.close()
        target=tuple(round(t/2) for t in layout['png'])
        assert all(abs(a-b)<=1 for a,b in zip(gray.size,target))
        gray=gray.crop((0,0,*target))
        with Image.open(png) as orig:
            companion=orig.convert('L').resize(target,Image.Resampling.LANCZOS)
        pair=compare(gray,companion)
        assert min(pair)>.998,(name,pair)
        grey=np.asarray(gray)
        counts=[]
        for label in layout['labels']:
            x0,y0,x1,y1=label['bbox']
            roi=grey[math.floor(y0*300/72):math.ceil(y1*300/72),math.floor(x0*300/72):math.ceil(x1*300/72)]
            counts.append(int(np.count_nonzero(roi<200)))
        assert min(counts)>4,(name,min(counts))
        if write:
            thumb=gray.copy()
            thumb.thumbnail((1024,1500),Image.Resampling.LANCZOS)
            thumb.save(WORK/('gray'+code+'.png'))
        reports[code]=dict(pdf_sha256=sha(pdf),companion_sha256=sha(png),independent_gray_300dpi_px=gray.size,
            label_boxes_with_ink=len(counts),minimum_ink_pixels=len(counts) and min(counts),
            matched_ink_fractions=pair,verdict='PASS')
        print(code,gray.size,pair,'labels',len(counts))
        gray.close()
        companion.close()
    def tone(h):
        r,g,b=bytes.fromhex(h.lstrip('#'))
        return round(.299*r+.587*g+.114*b,1)
    manifest=dict(engineering_release=False,verdict='PASS',renderer='PDFium via pypdfium2 '+version('pypdfium2'),
        intent='Independent grayscale spatial readback, without requiring identical antialiasing.',
        comparison='Ink < 200 must find gray <= 238 within 3 pixels at 300 dpi in both directions. Minimum 99.8% coverage.',
        luminance_8bit={c:tone(c) for c in INKS},redundant_encoding='Category labels, explicit values, silhouette shapes, line patterns.',
        figures=reports)
    if write:jwrite(AUDIT/'print_review.json',manifest)
    else:assert json.loads(json.dumps(manifest))==load(AUDIT/'print_review.json')
if __name__=='__main__':review('--verify' not in sys.argv)

