"""Alpha-bearing layers for the float32 linear Rec.2020 reference compositor."""
from functools import lru_cache
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import struct

import numpy as np
from PIL import Image, ImageDraw, ImageFont, __version__ as PILLOW_VERSION, features

import animation
from programme_dependencies import audio_source_identity
from project_store import atomic_write


FLOAT_ALPHA = 'gbrapf32le'
SRGB = ('bt709','iec61966-2-1','gbr','full','srgb')
DISPLAY_P3 = ('smpte432','iec61966-2-1','gbr','full','display-p3')
STILL_SUFFIXES = {'.png','.jpg','.jpeg'}
EXIF_ORIENTATION = {
    1:'',2:'hflip',3:'hflip,vflip',4:'vflip',
    5:'transpose=clock,hflip',6:'transpose=clock',7:'transpose=clock,vflip',8:'transpose=cclock',
}
VIDEO_ORIENTATION = {0:'',90:'transpose=clock',180:'hflip,vflip',270:'transpose=cclock'}
GEOMETRY = {'x':0,'y':0,'scale':1,'rotation':0}
TITLE_FONTS = {'segoe':'segoeui.ttf','arial':'arial.ttf','georgia':'georgia.ttf'}
TEXT_RENDERER = ('pillow-canvas-text-v1', PILLOW_VERSION, features.version('freetype2'),
                 features.version('raqm'), features.version('harfbuzz'), features.version('fribidi'))

# Linear RGB to XYZ relative to D65. ICC colorants are expressed in D50 PCS.
D65 = np.array([.9504559271, 1., 1.0890577508])
D50 = np.array([.9642, 1., .8249])
SRGB_XYZ_D65 = np.array([[.41239080, .35758434, .18048079],
                        [.21263901, .71516868, .07219232],
                        [.01933082, .11919478, .95053215]])
P3_XYZ_D65 = np.array([[.48657095, .26566769, .19821729],
                      [.22897456, .69173852, .07928691],
                      [0., .04511338, 1.04394437]])
D65_TO_D50 = np.array([[1.0478112, .0228866, -.0501270],
                      [.0295424, .9904844, -.0170491],
                      [-.0092345, .0150436, .7521316]])
SRGB_CHROMATICITY = (.3127, .3290, .64, .33, .30, .60, .15, .06)
SRGB_TRC = (2.4, 1/1.055, .055/1.055, 1/12.92, .04045)
ICC_TOLERANCE = .001
P3_PCS_TOLERANCE = .0003


def parameter(clip, name, initial, start):
    return re.sub(r'\bt\b','T',animation.expression({name:initial,**clip},name,start))


def uses_geometry(clip):
    return any(clip.get(key,initial)!=initial or clip.get('keys',{}).get(key)
               for key,initial in GEOMETRY.items())


def still_needs_frame_clock(clip, *, include_opacity=True):
    keys=clip.get('keys',{})
    if any(keys.get(name) for name in (*GEOMETRY, 'maskRadius', 'contrast', 'saturation')):
        return True
    return include_opacity and bool(clip.get('fadeIn') or clip.get('fadeOut') or keys.get('opacity'))


def icc_tags(profile):
    if (len(profile) < 132 or struct.unpack_from('>I',profile)[0] != len(profile) or profile[36:40] != b'acsp'
            or profile[8] not in (2,4) or profile[12:16] not in (b'mntr',b'scnr',b'spac')
            or profile[16:24]!=b'RGB XYZ '):
        raise ValueError('Expected a matrix RGB ICC profile with XYZ connection space')
    tags={}
    count=struct.unpack_from('>I',profile,128)[0]
    end=132+12*count
    if end>len(profile):
        raise ValueError('Truncated ICC tag table')
    for idx in range(count):
        name,offset,size=struct.unpack_from('>4sII',profile,132+12*idx)
        if (name in tags or offset%4 or offset<end or size<8 or offset+size>len(profile)
                or name.startswith((b'A2B',b'B2A',b'D2B',b'B2D'))):
            raise ValueError('Unsupported ICC tag table or alternate LUT transform')
        tags[name]=profile[offset:offset+size]
    return tags


def icc_fixed(tag,kind,count,offset=8):
    if len(tag)!=offset+count*4 or tag[:4]!=kind or tag[4:8]!=bytes(4):
        raise ValueError('Invalid ICC numeric tag')
    return np.frombuffer(tag[offset:],dtype='>i4').astype(np.float64)/65536


def is_srgb_curve(tag):
    if tag[:8]==b'para'+bytes(4):
        kind=tag[8:12]
        expected={b'\0\3\0\0':SRGB_TRC,b'\0\4\0\0':(*SRGB_TRC,0.,0.)}.get(kind)
        return expected is not None and np.allclose(
            icc_fixed(tag,b'para',len(expected),12),expected,rtol=0,atol=2/65536)
    if tag[:8]==b'curv'+bytes(4) and len(tag)>=12:
        count=struct.unpack_from('>I',tag,8)[0]
        if count>=256 and len(tag)==12+2*count:
            encoded=np.linspace(0.,1.,count)
            expected=np.where(encoded<=.04045,encoded/12.92,((encoded+.055)/1.055)**2.4)
            actual=np.frombuffer(tag[12:],dtype='>u2')/65535
            return np.allclose(actual,expected,rtol=0,atol=2/65535)
    return False


def photograph_icc(profile):
    """Recognize the colorants and transfer function, independent of the ICC description."""
    tags=icc_tags(profile)
    if not all(is_srgb_curve(tags[key]) for key in (b'rTRC',b'gTRC',b'bTRC')):
        raise ValueError('ICC transfer curves are not sRGB')
    white=icc_fixed(tags[b'wtpt'],b'XYZ ',3)
    colorants=np.column_stack([icc_fixed(tags[key],b'XYZ ',3) for key in (b'rXYZ',b'gXYZ',b'bXYZ')])
    tolerance=ICC_TOLERANCE
    if b'chad' in tags:
        adaptation=icc_fixed(tags[b'chad'],b'sf32',9).reshape((3,3))
        if not np.allclose(adaptation@D65,D50,rtol=0,atol=ICC_TOLERANCE):
            raise ValueError('ICC chromatic adaptation does not connect D65 to D50')
        colorants=np.linalg.solve(adaptation,colorants)
        candidates=((SRGB_XYZ_D65,SRGB),(P3_XYZ_D65,DISPLAY_P3))
    elif profile[8]==2:
        # Legacy IEC sRGB profiles sometimes omit chad and declare the native
        # white in wtpt. Require the standard D50-adapted sRGB colorants.
        candidates=((D65_TO_D50@SRGB_XYZ_D65,SRGB),)
    else:
        # Some v4 Display P3 profiles store the full Bradford-adapted transform
        # in the D50 colorants without recording the adaptation separately.
        illuminant=np.frombuffer(profile[68:80],dtype='>i4')/65536
        if (not np.allclose(illuminant,D50,rtol=0,atol=P3_PCS_TOLERANCE)
                or not np.allclose(white,D50,rtol=0,atol=P3_PCS_TOLERANCE)):
            raise ValueError('ICC without explicit chromatic adaptation requires a D50 PCS and media white')
        candidates=((D65_TO_D50@P3_XYZ_D65,DISPLAY_P3),)
        tolerance=P3_PCS_TOLERANCE
    if (not np.allclose(white,D50,rtol=0,atol=ICC_TOLERANCE)
            and (profile[8]!=2 or not np.allclose(white,D65,rtol=0,atol=ICC_TOLERANCE))):
        raise ValueError('ICC white point is outside the qualified profiles')
    for expected,color in candidates:
        if np.allclose(colorants,expected,rtol=0,atol=tolerance):
            if b'cicp' in tags:
                primaries=1 if color==SRGB else 12
                if tags[b'cicp']!=b'cicp'+bytes(4)+bytes((primaries,13,0,1)):
                    raise ValueError('ICC video color signaling conflicts with its RGB colorants or transfer')
            return color
    raise ValueError('ICC colorants do not match the qualified sRGB or Display P3 primaries')


def photo_info(path):
    return photo_contract(path)[:3]


def photo_contract(path):
    path=Path(path).resolve(strict=True)
    stat=path.stat()
    return _photo_contract(path,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,stat.st_ino)


@lru_cache(maxsize=128)
def _photo_contract(path, size, modified, changed, inode):
    with Image.open(path) as photo:
        if photo.format not in ('PNG','JPEG') or getattr(photo,'is_animated',False):
            raise ValueError('Managed HDR stills require a single PNG or JPEG picture')
        if photo.mode=='CMYK':
            raise ValueError('Convert CMYK stills to sRGB before using them in managed HDR')
        color=SRGB
        if 'icc_profile' in photo.info:
            profile=photo.info['icc_profile']
            if not isinstance(profile,bytes):
                raise ValueError('The photograph has an unreadable ICC profile')
            try:
                color=photograph_icc(profile)
            except (KeyError,ValueError,np.linalg.LinAlgError) as error:
                raise ValueError('Managed stills require a supported sRGB or Display P3 ICC profile') from error
        elif 'srgb' not in photo.info:
            gamma=photo.info.get('gamma')
            if gamma is not None and abs(gamma-.45455)>.002:
                raise ValueError('This PNG has a non-sRGB gamma declaration')
            chromaticity=photo.info.get('chromaticity')
            if chromaticity is not None and not np.allclose(
                    chromaticity,SRGB_CHROMATICITY,rtol=0,atol=ICC_TOLERANCE):
                raise ValueError('This PNG has non-sRGB chromaticities without a supported ICC profile')
        orientation=photo.getexif().get(274,1)
        if orientation not in EXIF_ORIENTATION:
            raise ValueError('Unsupported photograph orientation')
        w,h=photo.size
        if orientation>=5:
            w,h=h,w
        return w,h,EXIF_ORIENTATION[orientation],color


def canvas_text(clip):
    return clip.get('kind') == 'title' and clip.get('textLayout') in ('title', 'caption')


def title_font_path(name, *, required=False):
    try:
        if os.name == 'nt':
            return (Path(os.environ['WINDIR'])/'Fonts'/TITLE_FONTS[name]).resolve(strict=True)
        return Path(os.fsdecode(ImageFont.truetype('DejaVuSans.ttf', 15).path)).resolve(strict=True)
    except (OSError, KeyError) as error:
        if required:
            family = {'segoe':'Segoe UI', 'arial':'Arial', 'georgia':'Georgia'}.get(name, name)
            raise ValueError(f'The {family} text font is unavailable. Select an installed font.') from error
        if os.name == 'nt':
            raise
        return None


@lru_cache(maxsize=12)
def _read_font(identity):
    content = Path(identity[0]).read_bytes()
    return content, hashlib.sha256(content).hexdigest()


@lru_cache(maxsize=48)
def _canvas_font(identity, size):
    content, _ = _read_font(identity)
    return ImageFont.truetype(BytesIO(content), size)


def text_font_identity(clip):
    name = clip.get('titleFont', 'segoe')
    path = title_font_path(name, required=canvas_text(clip))
    if path is None:
        return None
    identity = tuple(audio_source_identity(path))
    if identity[1] is None:
        raise ValueError('The selected text font is no longer available. Select an installed font.')
    return identity


def text_recipe(clip):
    identity = text_font_identity(clip)
    return {'renderer':list(TEXT_RENDERER), 'path':identity[0], 'sha256':_read_font(identity)[1]}


def text_fonts_for(clips):
    styles = {clip.get('titleFont','segoe'):clip for clip in clips if canvas_text(clip)}
    return {name:text_recipe(clip) for name,clip in styles.items()}


def project_text_fonts(state):
    import sequences

    tracks = sequences.playback({'tracks':state.get('tracks',[])})['tracks']
    burnin = state.get('output',{}).get('captionBurnIn',True)
    return text_fonts_for(clip for track in tracks if not track.get('hidden') for clip in track['clips']
                          if burnin or clip.get('textLayout')!='caption')


def _wrap_caption(text, box, maximum):
    wrapped = []
    for original in text.split('\n'):
        line = ''
        for word in re.split('( +)', original):
            if not word or word.isspace():
                line += word
                continue
            left, _, right, _ = box(word)
            if right-left > maximum:
                raise ValueError('A caption word is too wide for the canvas. Reduce the size or add a line break.')
            left, _, right, _ = box(line+word)
            if right-left > maximum:
                if line.rstrip(' '):
                    wrapped.append(line.rstrip(' '))
                line = word
            else:
                line += word
        wrapped.append(line.rstrip(' '))
    return '\n'.join(wrapped)


def _text_layout(clip, width, height, identity):
    text = clip.get('text', '')
    size = max(15, int(width*clip.get('fontScale', .048)))
    font = _canvas_font(identity, size)
    caption = clip['textLayout'] == 'caption'
    spacing = max(1, round(size*.22)) if caption else 4
    border = max(1, round(size*.24)) if caption else round(width*14/1920)
    margin_x = round(width*(.08 if caption else .04))
    margin_y = round(height*(.08 if caption else .04))
    draw = ImageDraw.Draw(Image.new('L', (1, 1)))

    def box(value):
        return draw.multiline_textbbox((0, 0), value, font=font, align='center', spacing=spacing)

    if caption:
        text = _wrap_caption(text, box, width-2*(margin_x+border))
    left, top, right, bottom = box(text)
    tw, th = right-left, bottom-top
    x = (width-tw)//2
    y = (height-th)//2
    if clip.get('titleAlign', 'center') == 'lower':
        y = height-margin_y-th-border if caption else int(height*.78)
    if (text and (x-border < margin_x or x+tw+border > width-margin_x or
                  y-border < margin_y or y+th+border > height-margin_y)):
        label = 'Caption' if caption else 'Title'
        raise ValueError(f'{label} does not fit the canvas. Shorten the text, reduce the size or change placement.')
    return text, font, spacing, border, (x-left, y-top), (x, y, x+tw, y+th)


def validate_text_layout(clip, width, height):
    """Validate authored text against the same font and canvas as the renderer."""
    if canvas_text(clip):
        _text_layout(clip, width, height, text_font_identity(clip))


def _canvas_title_image(clip, width, height, folder, canvas_size, font_pins):
    canvas_size = tuple(canvas_size or (width, height))
    identity = text_font_identity(clip)
    digest = _read_font(identity)[1]
    if font_pins is not None:
        expected = font_pins.get(clip.get('titleFont','segoe'))
        if expected != {'renderer':list(TEXT_RENDERER), 'path':identity[0], 'sha256':digest}:
            raise ValueError('The selected text font or renderer changed. Prepare the preview or export again.')
    style = (clip.get('text', ''), clip['textLayout'], clip.get('fontScale', .048),
             clip.get('titleAlign', 'center'), clip.get('color', 'white'), clip.get('captionBackground', True))
    appearance = (TEXT_RENDERER, digest, canvas_size, width, height, style)
    token = hashlib.sha256(repr(appearance).encode()).hexdigest()
    path = Path(folder)/f'canvas-text-{token}.png'
    if path.exists():
        return path
    text, font, spacing, border, origin, (left, top, right, bottom) = _text_layout(clip, *canvas_size, identity)
    canvas = Image.new('RGBA', canvas_size)
    if text:
        if clip['textLayout'] == 'title' or clip.get('captionBackground', True):
            alpha = 165 if clip['textLayout'] == 'caption' else 89
            ImageDraw.Draw(canvas).rectangle((left-border, top-border, right+border, bottom+border),
                                             fill=(0, 0, 0, alpha))
        glyphs = Image.new('RGBA', canvas.size)
        ImageDraw.Draw(glyphs).multiline_text(origin, text, font=font, align='center', spacing=spacing,
                                              fill=clip.get('color', 'white'))
        canvas.alpha_composite(glyphs)
    if canvas.size != (width, height):
        canvas = canvas.resize((width, height), Image.Resampling.LANCZOS)
    packed = BytesIO()
    canvas.save(packed, format='PNG')
    atomic_write(path, packed.getvalue())
    return path


def title_image(clip, width, height, folder, *, canvas_size=None, font_pins=None):
    if canvas_text(clip):
        return _canvas_title_image(clip, width, height, folder, canvas_size, font_pins)
    text=clip.get('text','')
    size=max(15,int(width*clip.get('fontScale',.048)))
    appearance=(text,width,height,size,clip.get('titleAlign','center'),clip.get('color','white'),
                clip.get('titleFont','segoe'))
    token=hashlib.sha256(repr(appearance).encode()).hexdigest()
    path=Path(folder)/f'hdr-title-{token}.png'
    if path.exists():
        return path
    if os.name=='nt':
        font=ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/TITLE_FONTS[appearance[-1]]),size)
    else:
        try:
            font=ImageFont.truetype('DejaVuSans.ttf',size)
        except OSError:
            font=ImageFont.load_default(size=size)
    canvas=Image.new('RGBA',(width,height))
    if text:
        draw=ImageDraw.Draw(canvas)
        left,top,right,bottom=draw.multiline_textbbox((0,0),text,font=font,align='center')
        tw,th=right-left,bottom-top
        x=(width-tw)//2
        y=int(height*.78) if appearance[4]=='lower' else (height-th)//2
        border=round(width*14/1920)
        draw.rectangle((x-border,y-border,x+tw+border,y+th+border),fill=(0,0,0,89))
        # Draw glyph coverage on its own layer so anti-aliased edges preserve
        # the translucent title box underneath.
        glyphs=Image.new('RGBA',canvas.size)
        ImageDraw.Draw(glyphs).multiline_text((x-left,y-top),text,font=font,align='center',fill=appearance[5])
        canvas.alpha_composite(glyphs)
    canvas.save(path)
    return path


def picture_alpha(filters, label, result, number, *, hold='', tail='', opacity=None):
    rgb,alpha=f'picture{number}',f'alpha{number}'
    # Copy directly from GBRA planes. This preserves values above 1.0
    # without intermediate grayscale RGB buffers or swscale conversion.
    filters.append(f'{label}split=2[{rgb}][{alpha}]')
    filters.append(f'[{rgb}]mergeplanes=0x000102:format=gbrpf32le{hold}{tail}[{result}]')
    if opacity is None:
        filters.append(f'[{alpha}]mergeplanes=0x030303:format=gbrpf32le[{result}mask]')
    else:
        coverage=opacity_expression(opacity,'lum')
        filters.append(f'[{alpha}]extractplanes=a,setparams=colorspace=gbr:range=full{hold},'
                       f"geq=lum='{coverage}':i=nearest,format=grayf32le{tail},"
                       f'mergeplanes=0x000000:format=gbrpf32le[{result}mask]')


def bounded_title(path, canvas):
    """Integer support of a generated, already output-sized text raster."""
    with Image.open(path) as image:
        if image.mode != 'RGBA' or image.size != canvas:return None
        box=image.getchannel('A').getbbox()
    if not box:return None
    x,y,r,b=box
    # Keep zimg's small-plane minimum and amortize the background rebuild.
    if min(r-x,b-y)<16 or (r-x)*(b-y)>canvas[0]*canvas[1]//2:return None
    return (x,y,r-x,b-y)


def creative_region(clip,path,canvas,source,transform,has_mask,adjusted):
    if transform or has_mask:return None
    if clip['kind']=='title':
        return None if adjusted else bounded_title(path,canvas)
    if clip['kind']!='video' or clip.get('fit','contain')!='contain':return None
    w,h=canvas
    rw,rh=fitted_size(source,canvas,'contain')
    if min(rw,rh)<16 or (rw,rh)==canvas:return None
    return ((w-rw)//2,(h-rh)//2,rw,rh)


def patch_canvas(filters, background, label, canvas, patch):
    """Split only the unchanged borders around a rectangular working-RGB patch."""
    w,h=canvas;x,y,rw,rh=patch
    rects={'center':(x,y,rw,rh)}
    if y:rects['top']=(0,0,w,y)
    if y+rh<h:rects['bottom']=(0,y+rh,w,h-y-rh)
    if x:rects['left']=(0,y,x,rh)
    if x+rw<w:rects['right']=(x+rw,y,w-x-rw,rh)
    f=lambda suffix:'['+label+suffix+']'
    filters.append('['+background+']split='+str(len(rects))+''.join(f(k+'in') for k in rects))
    for k,(at,bt,cw,ch) in rects.items():
        filters.append(f(k+'in')+f'crop={cw}:{ch}:{at}:{bt}'+f(k))
    def assemble(picture):
        for axis,before,after in [('h','left','right'),('v','top','bottom')]:
            bands=([f(before)] if before in rects else [])+[picture]+([f(after)] if after in rects else [])
            if len(bands)>1:
                picture=f(axis)
                filters.append(''.join(bands)+f'{axis}stack=inputs={len(bands)}:shortest=1'+picture)
        return picture
    return label+'center',assemble


def linear_still(filters, index, transfer, *, crop=None):
    original=f'photo{index}'
    r,g,b,a=[original+plane for plane in 'rgba']
    region = f'crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]},' if crop else ''
    filters.append(f'[{index}:v]{region}scale=in_range=auto:out_range=full,format=gbrap16le,'
                   f'extractplanes=r+g+b+a[{r}][{g}][{b}][{a}]')
    # zimg's alpha-aware transfer associates straight RGB in its input
    # encoding. Decode RGB independently so linearization precedes premultiply.
    filters.append(f'[{g}][{b}][{r}]mergeplanes=0x001020:format=gbrp16le,'
                   f'{transfer},format=gbrpf32le,extractplanes=r+g+b[{r}32][{g}32][{b}32]')
    filters.append(f'[{a}]scale=in_range=full:out_range=full,format=grayf32le[{original}a32]')
    return f'[{g}32][{b}32][{r}32][{a}32]mergeplanes=0x00102030:format={FLOAT_ALPHA}'


def luma_linear(p,t,m,r):
    return f'zscale=threads=1:agamma=0:pin={p}:tin={t}:min={m}:rin={r}:p=2020:t=linear:m=gbr:r=full:npl=100'


def camera_linear(profile, signal_range, white, *, alpha=False):
    """Expand source range and BT.2020 NCL matrix *before* the camera transfer."""
    import color_management as color
    fmt = 'gbrapf32le' if alpha else 'gbrpf32le'
    encoded = luma_linear('2020','linear','2020_ncl',signal_range)+',format='+fmt
    def rgb(fn):
        fields = [f"{p}='{fn(p)}'" for p in 'rgb']
        if alpha:
            fields.append("a='alpha(X,Y)'")
        return 'geq='+':'.join(fields)+':i=nearest'
    if profile == color.HLG_REFERENCE:
        # BT.2100-3 reference display: D65, 1000 cd/m², ideal black, gamma 1.2.
        inverse = rgb(lambda p: f'st(0,clip({p}(X,Y),0,1));if(lte(ld(0),.5),ld(0)^2/3,(exp((ld(0)-.559910729529562)/.17883277)+.28466892)/12)')
        display = rgb(lambda p: f'{p}(X,Y)*10*pow(.2627*r(X,Y)+.678*g(X,Y)+.0593*b(X,Y),.2)')
        return ','.join((encoded,inverse,display))
    if profile != color.SAMSUNG_LOG:
        raise ValueError('Unknown camera transfer')
    # Samsung Log White Paper (2025), Normalized Log to Scene Linear.
    # Preserve the signed toe and scene highlights. The nominal signal ends at 1.
    inverse = rgb(lambda p: f'st(0,min(1,{p}(X,Y)));{white/100!r}*if(lt(ld(0),0),-.05,if(lt(ld(0),.206561909),.016904-pow(10,(ld(0)+.24597)/-.20942),pow(10,(ld(0)-.720504856)/.258984868)-.0003645))')
    return encoded+','+inverse


def fitted_size(source, canvas, fit):
    sw,sh=source
    w,h=canvas
    scale=(max if fit=='cover' else min)(w/sw,h/sh)
    return max(1,round(sw*scale)),max(1,round(sh*scale))


def canvas_fit(filters, chain, label, *, source, canvas, fit, fps, opaque_camera=False, reuse_padding=False):
    sw,sh=source
    w,h=canvas
    rw,rh=fitted_size(source,canvas,fit)
    pixel_format = 'gbrpf32le' if opaque_camera else FLOAT_ALPHA
    if (rw,rh)!=(sw,sh):
        chain+=f',zscale=threads=1:w={rw}:h={rh}:filter=bilinear,format={pixel_format}'
    if fit=='cover':
        return chain+f',crop={w}:{h}'
    if (rw,rh)==(w,h):
        return chain
    matte=luma_linear(*SRGB[:4])

    def padded(input_label, edges, sizes, horizontal):
        pads=[]
        for suffix,extent in zip(('left','right'),edges):
            if extent:
                ww,hh=sizes(extent)
                name=label+('h' if horizontal else 'v')+suffix
                hold = f',trim=end_frame=1,loop=loop=-1:size=1:start=0,setpts=N/(({fps})*TB)' if opaque_camera or reuse_padding else ''
                filters.append(f'color=black@0:s={ww}x{hh}:r={fps},format=gbrap16le,{matte},'
                               f'format={pixel_format}{hold}[{name}]')
                pads.append(f'[{name}]')
            else:
                pads.append('')
        sources=pads[0]+f'[{input_label}]'+pads[1]
        filter_name='hstack' if horizontal else 'vstack'
        return sources+f'{filter_name}=inputs={1+sum(map(bool,pads))}:shortest=1'

    original=label+'source'
    filters.append(chain+f'[{original}]')
    if rw<w:
        ahead=(w-rw)//2
        chain=padded(original,(ahead,w-rw-ahead),lambda extent:(extent,rh),True)
        if rh==h:
            return chain
        original=label+'wide'
        filters.append(chain+f'[{original}]')
    ahead=(h-rh)//2
    return padded(original,(ahead,h-rh-ahead),lambda extent:(w,extent),False)


def transform(clip, start):
    scale=parameter(clip,'scale',1,start)
    x=parameter(clip,'x',0,start)
    y=parameter(clip,'y',0,start)
    degrees=parameter(clip,'rotation',0,start)
    # Each FFmpeg slice owns expression registers and starts every row at
    # X=0. Hoist row-invariant terms while preserving the bilinear mapping.
    angle=f'({degrees})*PI/180'
    setup=(f'ifnot(X,st(6,({scale}));st(7,W*({x}));'
           f'st(1,(Y-(H-1)/2-H*({y}))/ld(6));st(2,cos({angle}));st(3,sin({angle})));'
           'st(0,(X-(W-1)/2-ld(7))/ld(6));'
           'st(4,(W-1)/2+ld(0)*ld(2)+ld(1)*ld(3));'
           'st(5,(H-1)/2-ld(0)*ld(3)+ld(1)*ld(2));')
    inside='between(ld(4),-0.5,W-0.5)*between(ld(5),-0.5,H-0.5)'
    return 'geq='+':'.join(
        f"{name}='{setup}if({inside},{plane}(ld(4),ld(5)),0)'"
        for name,plane in (('r','r'),('g','g'),('b','b'),('a','alpha')))


def soft_mask(clip,start):
    radius=parameter(clip,'maskRadius',.5,start)
    x=f'abs((X+.5)/W-.5)/({radius})'
    y=f'abs((Y+.5)/H-.5)/({radius})'
    distance=f'hypot({x},{y})' if clip['mask']=='ellipse' else f'max({x},{y})'
    mask=f'clip((1-({distance}))/{max(.00001,clip.get("feather",.1)):.12g},0,1)'
    channels=[f"{plane}='{fn}(X,Y)*({mask})'"
              for plane,fn in (('r','r'),('g','g'),('b','b'),('a','alpha'))]
    return 'geq='+':'.join(channels)+':i=nearest'


def opacity_expression(alpha, sample):
    value=f'{sample}(X,Y)'
    if 'T' in alpha:
        return f'ifnot(X,st(0,({alpha})));clip({value}*ld(0),0,1)'
    return f'clip({value}*({alpha}),0,1)'


def matte_expression(clip, start, alpha, gain):
    contrast=parameter(clip,'contrast',1,start)
    saturation=parameter(clip,'saturation',1,start)
    if contrast=='1' and saturation=='1':
        channels=[f"{p}='{p}(X,Y)*{gain:.12g}'" for p in 'rgb']
    else:
        setup=('st(0,r(X,Y));st(1,g(X,Y));st(2,b(X,Y));'
               'st(3,.2627*ld(0)+.6780*ld(1)+.0593*ld(2));'
               'st(4,min(ld(0),min(ld(1),ld(2))));'
               f'st(5,min(({saturation}),ld(3)/max(1e-12,ld(3)-ld(4))));'
               f'st(6,max(0,.18+(ld(3)*{gain:.12g}-.18)*({contrast})));')
        channels=[f"{p}='{setup}if(gt(ld(3),1e-12),ld(6)*(ld(3)+(ld({i})-ld(3))*ld(5))/ld(3),ld(6))'"
                  for i,p in enumerate('rgb')]
    opacity = 'alpha(X,Y)' if alpha is None else opacity_expression(alpha,'alpha')
    return 'geq='+':'.join([*channels, f"a='{opacity}'"])+':i=nearest'
