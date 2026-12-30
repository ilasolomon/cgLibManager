"""Finds and makes small pictures. Pillow is used when it is there; without it, pictures are shown as they are."""
import gzip
import hashlib
import os
import re
import struct
import zlib

GOOD = re.compile(r'preview|thumb|cover|render|beauty|splash|reference|hero|screenshot|header|turntable|poster|showcase', re.I)
NOT = re.compile(r'(^|[/_ .-])(textures?|sourceimages|maps?|tex|fbm|icons?|\.?mayaswatches|swatch(es)?|hdris?|licen[cs]es?)(/|$)|\.fbm/', re.I)
MAPS = re.compile(r'(^|[_ .-])(diff(use)?|dif|albedo|base_?color|colou?r|col|normals?|norm|nrm|nor|rough(ness)?|roughdk|metal(lic|ness)?|spec(ular)?|refl|height|disp(lacement)?|ao|opacity|alpha|mask\d*|gloss(iness)?|bump|id|emissi(ve|on)|uv|orm|arm|sss|transparency)(?=[_ .\d-]|$)|BaseColor$|\d{4}$', re.I)
TYPES = {'.jpg', '.jpeg', '.png', '.webp'}
SIZE = 512


def ext(p):
    return os.path.splitext(p)[1].lower()


def kind(b):
    """the file type of picture data, from its first bytes; '' when it is none that a browser shows"""
    return '.jpg' if b[:3] == b'\xff\xd8\xff' else '.png' if b[:8] == b'\x89PNG\r\n\x1a\n' else '.webp' if b[:4] == b'RIFF' and b[8:12] == b'WEBP' else ''


def candidates(d, F):
    """files in a folder that may show what it holds, the best first: [(path, time)]. A picture that is not a texture, then previews inside .blend files"""
    r = []
    for f, size, t in F:
        n = f.count('/')
        if ext(f) not in TYPES or n > 3 or not 8000 <= size <= 60e6:
            continue
        where, _, b = f.rpartition('/')
        b = os.path.splitext(b)[0]
        g = bool(GOOD.search(b)) * 2 + bool(GOOD.search(where))
        if NOT.search(where + '/') or MAPS.search(b) and not g:
            continue
        if g or n < 2:
            r.append((-g, n, f.lower(), f, t))
    B = sorted((x for x in F if ext(x[0]) == '.blend' and x[0].count('/') < 3), key=lambda x: (x[0].count('/'), -x[1]))[:3]
    return [(os.path.join(d, *f.split('/')), t) for f, t in [(x[3], x[4]) for x in sorted(r)[:1]] + [(x[0], x[2]) for x in B]]


def blend(p):
    """the preview that Blender keeps inside a .blend: (width, height, rows of RGBA from the top), or None"""
    with open(p, 'rb') as f:
        h = f.read(4)
    if h == b'\x28\xb5\x2f\xfd':
        return None                     # packed with Zstandard, which Python cannot unpack
    with (gzip.open(p) if h[:2] == b'\x1f\x8b' else open(p, 'rb')) as f:
        h = f.read(12)
        if h[:7] != b'BLENDER':
            return None
        if h[7:8] in b'_-':
            n, o, new = 24 if h[7:8] == b'-' else 20, '>' if h[8:9] == b'V' else '<', False
        else:
            f.read(int(h[7:9]) - 12)
            n, o, new = 32, '<', True
        for _ in range(12):
            b = f.read(n)
            if len(b) < n:
                return None
            size = struct.unpack(o + 'q', b[16:24])[0] if new else struct.unpack(o + 'i', b[4:8])[0]
            if b[:4] == b'TEST':
                w, h = struct.unpack(o + '2i', f.read(8))
                if not (0 < w <= 1024 and 0 < h <= 1024):
                    return None
                px = f.read(w * h * 4)
                if len(px) < w * h * 4 or max(max(px[0::4]), max(px[1::4]), max(px[2::4])) <= 8:
                    return None         # empty
                return w, h, [px[y * w * 4:(y + 1) * w * 4] for y in range(h - 1, -1, -1)]
            if b[:4] == b'ENDB' or size < 0:
                return None
            f.seek(size, 1)


def png(w, h, rows):
    part = lambda k, b: struct.pack('>I', len(b)) + k + b + struct.pack('>I', zlib.crc32(k + b))
    return b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>2I5B', w, h, 8, 6, 0, 0, 0)) + part(b'IDAT', zlib.compress(b''.join(b'\0' + r for r in rows), 6)) + part(b'IEND', b'')


def shrink(src):
    """a small .jpg of a picture; None without Pillow or when it is damaged"""
    try:
        import io
        from PIL import Image, ImageOps
        with Image.open(src) as im:
            im.draft('RGB', (SIZE * 2, SIZE * 2))
            im = ImageOps.exif_transpose(im)
            im.thumbnail((SIZE, SIZE))
            if im.mode in ('RGBA', 'LA', 'P', 'PA'):
                im = im.convert('RGBA')
                b = Image.new('RGBA', im.size, (92, 94, 98, 255))
                b.alpha_composite(im)
                im = b
            o = io.BytesIO()
            im.convert('RGB').save(o, 'JPEG', quality=85)
            return o.getvalue()
    except Exception:
        return None


def small(sources, folder):
    """the file to show for the first of the sources that gives a picture, or ''. Copies are kept in the folder"""
    for src in sources:
        try:
            t = os.stat(src)
        except OSError:
            continue
        k = os.path.join(folder, hashlib.sha256(f'{src}|{t.st_mtime_ns}|{t.st_size}'.encode('utf-8', 'surrogatepass')).hexdigest()[:24])
        for x in ('.jpg', '.png'):
            if os.path.isfile(k + x):
                return k + x
        if os.path.isfile(k + '.none'):
            continue
        b, x = None, '.jpg'
        try:
            if ext(src) == '.blend':
                r = blend(src)
                b, x = (png(*r), '.png') if r else (None, '')
            else:
                b = shrink(src)
                if not b:
                    return src
        except (OSError, EOFError, ValueError, struct.error, zlib.error):
            pass
        try:
            os.makedirs(folder, exist_ok=True)
            f = k + (x if b else '.none')
            n = f'{f}.{os.getpid()}.{id(b)}.tmp'
            with open(n, 'wb') as h:
                h.write(b or b'')
            os.replace(n, f)
        except OSError:
            return ''
        if b:
            return f
    return ''
