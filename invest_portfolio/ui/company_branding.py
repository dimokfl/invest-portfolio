"""Nonblocking public-logo controller and circular, high-DPI company avatars."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from threading import Lock
from functools import lru_cache
import re,hashlib,time,sqlite3,math
from pathlib import Path
from PyQt6.QtCore import QObject,pyqtSignal,QRectF,Qt,QTimer
from PyQt6.QtGui import QIcon,QPixmap,QPainter,QPainterPath,QColor,QFont,QFontMetrics
from features.company_logos import LogoCache,request_for_row
from ui.horizon import TOKENS

def initials(name):
    if re.match(r'^ОФЗ(?:\s|[0-9])',str(name),re.I):return 'РФ'
    text=re.sub(r'\b(?:ПАО|ООО|АО|ОАО|ЗАО)\b','',str(name),flags=re.I)
    words=re.findall(r'[A-Za-zА-Яа-яЁё0-9]+',text)
    if not words:return '?'
    if re.fullmatch(r'[A-Za-zА-Яа-яЁё]+[0-9]+',words[0]):return (words[0][0]+re.search(r'[0-9]',words[0]).group()).upper()
    return (words[0][:2] if len(words)==1 else words[0][0]+words[1][0]).upper()

@lru_cache(maxsize=512)
def brand_frame(data):
    """Fit artwork, not its transparent/flat margins; keep branded full tiles."""
    from PIL import Image,ImageChops
    from io import BytesIO
    from collections import Counter
    try:
        with Image.open(BytesIO(data)) as source:
            image=source.convert('RGBA');w,h=image.size
            if not (16<=w<=1024 and 16<=h<=1024):return None
            edges=[image.getpixel((x,y)) for x,y in
                   [(x,0) for x in range(w)]+[(x,h-1) for x in range(w)]+
                   [(0,y) for y in range(h)]+[(w-1,y) for y in range(h)]]
            def refine(matte,bounds):
                # Some exports place a complete colored brand tile in a white
                # or transparent square. Remove that export margin, retaining
                # the inner tile color and its actual glyph as separate layers.
                for _ in range(2):
                    # Refinement removes export whitespace only. A white square
                    # inside an established colored tile is part of the mark.
                    if not all(channel>=245 for channel in matte[:3]):break
                    left,top,right,bottom=bounds;cw=right-left;ch=bottom-top
                    if min(cw,ch)<16 or not .8<cw/ch<1.25:break
                    crop=image.crop(bounds)
                    perimeter=[crop.getpixel(point) for point in
                               [(x,0) for x in range(cw)]+[(x,ch-1) for x in range(cw)]+
                               [(0,y) for y in range(ch)]+[(cw-1,y) for y in range(ch)]]
                    inner,count=Counter(perimeter).most_common(1)[0]
                    if inner[3]<251 or count/len(perimeter)<.92 or inner==matte:break
                    difference=ImageChops.difference(crop.convert('RGB'),Image.new('RGB',crop.size,inner[:3]));channels=difference.split()
                    mask=ImageChops.lighter(ImageChops.lighter(channels[0],channels[1]),channels[2]).point(lambda value:255 if value>10 else 0)
                    foreground=ImageChops.multiply(mask,crop.getchannel('A')).getbbox()
                    if foreground is None:break
                    a,b,c,d=foreground;bounds=(left+a,top+b,left+c,top+d);matte=inner
                return matte,bounds,False
            color,count=Counter(edges).most_common(1)[0]
            alpha=image.getchannel('A');bounds=alpha.getbbox()
            if bounds is None:return None
            if color[3]>250 and count/len(edges)>.92:
                rgb=image.convert('RGB');difference=ImageChops.difference(rgb,Image.new('RGB',image.size,color[:3]))
                channels=difference.split();mask=ImageChops.lighter(ImageChops.lighter(channels[0],channels[1]),channels[2]).point(lambda value:255 if value>10 else 0)
                bounds=ImageChops.multiply(mask,alpha).getbbox()
                return refine(color,bounds or (0,0,w,h))
            if any(pixel[3]<250 for pixel in edges):
                # A source already supplied as a filled circular badge should
                # fill the mask, rather than acquire a second white circle.
                occupied=sum(alpha.histogram()[250:])/(w*h)
                if w==h and bounds==(0,0,w,h) and .65<occupied<.86:
                    probes=[(w//2,h//10),(w//2,9*h//10),(w//10,h//2),(9*w//10,h//2)]
                    if all(alpha.getpixel(point)>250 for point in probes):return (255,255,255,255),(0,0,w,h),True
                return refine((255,255,255,255),bounds)
            # Nonuniform opaque backgrounds (e.g. branded gradients) are tiles,
            # not removable margins. Preserve their original composition.
            return (255,255,255,255),(0,0,w,h),True
    except (OSError,ValueError):return None


@lru_cache(maxsize=512)
def circular_icon(data,label,theme):
    tokens=TOKENS[theme];icon=QIcon()
    for size in (32,48,64,96,128):
        pix=QPixmap(size,size);pix.fill(Qt.GlobalColor.transparent);p=QPainter(pix);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        circle=QPainterPath();circle.addEllipse(QRectF(1,1,size-2,size-2));p.setClipPath(circle)
        backgrounds=('#163D59','#58401C','#14484A','#413961','#583545','#334450')
        fallback=backgrounds[int(hashlib.sha256(label.encode('utf8')).hexdigest()[:8],16)%len(backgrounds)]
        p.fillRect(pix.rect(),QColor('#FFFFFF' if data else fallback))
        if data:
            image=QPixmap();valid=image.loadFromData(data,'PNG')
            if valid:
                frame=brand_frame(data)
                if frame is not None:
                    matte,bounds,full_tile=frame;p.fillRect(pix.rect(),QColor(*matte))
                    if not full_tile:
                        left,top,right,bottom=bounds;width=right-left;height=bottom-top
                        scale=.84*(size-2)/math.hypot(width,height)
                        target=QRectF((size-width*scale)/2,(size-height*scale)/2,width*scale,height*scale)
                        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                        p.drawPixmap(target,image,QRectF(left,top,width,height))
                    else:
                        image=image.scaled(size,size,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                        p.drawPixmap((size-image.width())//2,(size-image.height())//2,image)
                else:
                    image=image.scaled(size,size,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                    p.drawPixmap((size-image.width())//2,(size-image.height())//2,image)
        else:
            font=QFont('Segoe UI');font.setPixelSize(round(size*.36));font.setWeight(QFont.Weight.DemiBold);p.setFont(font);p.setPen(QColor('#F4F7FB'))
            p.drawText(pix.rect(),Qt.AlignmentFlag.AlignCenter,label)
        p.setClipping(False);p.setPen(QColor(tokens['border']));p.drawEllipse(QRectF(1,1,size-2,size-2));p.end();icon.addPixmap(pix)
    return icon

class LogoController(QObject):
    changed=pyqtSignal(str)
    _arrived=pyqtSignal(str)
    def __init__(self,folder,parent=None,*,enabled=False,fetcher=None,clock=None):
        super().__init__(parent);self.cache=LogoCache(folder,database=enabled and fetcher is None);self.enabled=enabled;self.fetcher=fetcher or self.cache.fetch;self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.directory=None;self._directory_pending=False
        if enabled and fetcher is None:
            try:
                from features.issuer_directory import DirectoryStore
                self.directory=DirectoryStore(Path(folder).parent/"issuer-directory.sqlite3");self.directory.ensure_seed()
            except (OSError,ValueError,sqlite3.Error):self.directory=None
        self._pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='public-logos');self._pending=set();self._memo={};self._cooldown={};self._lock=Lock();self._closed=False
        self._arrived.connect(self._received)
        self._timer=QTimer(self);self._timer.setInterval(3600000);self._timer.timeout.connect(self._scheduled_refresh)
        if enabled:self._timer.start();self._refresh_directory()
    def _scheduled_refresh(self):
        self.changed.emit('expiry');self._refresh_directory()
    def _refresh_directory(self):
        if self.directory is None or self._directory_pending or self._closed:return
        self._directory_pending=True
        def work():
            try:self.directory.refresh(cancelled=lambda:self._closed)
            except (OSError,ValueError,sqlite3.Error):pass
            finally:
                self._directory_pending=False
                if not self._closed:
                    try:self._arrived.emit('directory')
                    except RuntimeError:pass
        self._pool.submit(work)
    def _received(self,key):
        if self._closed:return
        self._memo.pop(key,None);self.changed.emit(key)
    def request(self,request):
        if request is None or not self.enabled or self._closed:return
        with self._lock:
            if request.key in self._pending or time.monotonic()<self._cooldown.get(request.key,0):return
            self._pending.add(request.key)
        def work():
            try:self.fetcher(request)
            except (OSError,ValueError):pass
            finally:
                with self._lock:self._pending.discard(request.key);self._cooldown[request.key]=time.monotonic()+300
                if not self._closed:
                    try:self._arrived.emit(request.key)
                    except RuntimeError:pass
        self._pool.submit(work)
    def icon(self,row,theme):
        req=request_for_row(row,self.directory);state=None
        if req is not None:
            if req.key not in self._memo:self._memo[req.key]=self.cache.load(req,self.clock())
            state=self._memo[req.key]
            if state['refresh'] or self.clock()>=state['retry_at']:self.request(req)
        data=state['image'] if state else None
        return circular_icon(data,initials(row.get('name') or row.get('ticker')),theme)
    def close(self):
        self._closed=True;self._timer.stop();self._pool.shutdown(wait=False,cancel_futures=True)
