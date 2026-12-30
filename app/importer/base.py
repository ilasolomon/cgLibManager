"""Small things that the parts of the importer share."""
import errno,hashlib,os,re,shutil,stat,sys,unicodedata
from ..data import Problem
from ..system import alive,patient
ORDER=['.gltf','.glb','.blend','.usd','.usdc','.usda','.usdz','.fbx','.obj','.dae','.abc','.stl','.ply']      # models Blender reads, best first
OTHER={'.spsm','.sbsar','.ma','.mb','.max','.3ds','.c4d','.ztl','.hip','.hipnc','.hiplc','.spp','.lwo','.skp','.stp','.step','.zpr'}
SCENE={'.ma','.mb','.hip','.hipnc','.hiplc'}
IMAGE={'.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr','.hdr','.dds','.psd','.tx','.rat','.gif'}
ARCH={'.zip','.rar','.7z','.tar','.gz','.tgz','.bz2','.xz'}; DOC={'.txt','.pdf','.html','.htm','.url','.md','.rtf','.doc','.docx','.webloc'}
SIDE={'.bin','.mtl'}
JUNK=re.compile(r'(?i)^(\._.*|\.ds_store|thumbs\.db|desktop\.ini)$'); JUNKDIR={'__macosx','.mayaswatches','.git'}
ext=lambda p:os.path.splitext(p)[1].lower(); stem=lambda p:os.path.splitext(os.path.basename(p))[0]
class Stopped(Exception): pass
PARTIAL=('.part','.crdownload','.partial','.opdownload','.download','.!ut','.aria2')          # what browsers and download programs add while a file arrives
def slug(s): return re.sub(r'_+','_',re.sub(r'[^A-Za-z0-9]+','_',''.join(c for c in unicodedata.normalize('NFKD',s) if not unicodedata.combining(c)))).strip('_')      # accents go, the letters stay
def words(s): return [w for w in re.findall(r'[a-z]+|\d+',re.sub(r'([a-z])([A-Z])',r'\1 \2',s).lower())]
def md5(p):
    h=hashlib.md5()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.digest()
def walk(d):
    for r,ds,fs in os.walk(d):
        for f in fs: yield os.path.join(r,f)
def free(p):
    """a path that does not exist yet"""
    a,b=os.path.splitext(p); k=2
    while os.path.exists(p): p=f'{a}_{k}{b}'; k+=1
    return p
def state_of(p):
    """to notice that a file or folder changes: names, sizes and times"""
    try:
        if not os.path.isdir(p): q=os.stat(p); return q.st_size,q.st_mtime_ns
        return sorted((os.path.relpath(f,p),*state_of(f)) for f in walk(p))
    except OSError: return ()
def explain(x):
    """an error of the system in plain words, or '' """
    n=getattr(x,'winerror',None); f=x.filename2 or x.filename or ''; f=f if isinstance(f,str) else ''
    if x.errno==errno.ENOSPC or n in(39,112): return 'The drive is full. Nothing was added to the library.'
    if n in(21,53,55,59,64,67,121,1167,1231) or x.errno in(errno.EIO,errno.ENODEV): return 'The drive or network folder cannot be reached. Try again when it is back.'
    if n==206 or x.errno==errno.ENAMETOOLONG or n==3 and len(f)>250: return f'This path is too long for the system: {f}'
    if x.errno in(errno.EACCES,errno.EPERM,errno.EROFS) or n in(5,32,33): return f"{f or 'A file'} cannot be used: another program has it open, or writing is not allowed there."
    if x.errno==errno.ENOENT: return f"{f or 'A file'} is gone."
    return ''
def writable(p):
    """take write protection off, and nothing else: on Linux the other rights are in the same number"""
    os.chmod(p,stat.S_IMODE(os.stat(p).st_mode)|stat.S_IWRITE|stat.S_IREAD)
def wipe(d):
    """remove a working folder of the importer, write-protected files in it too"""
    def again(f,p,_):
        if f not in(os.unlink,os.rmdir,os.remove): return
        try:
            if os.name!='nt': os.chmod(os.path.dirname(p),0o700)          # there the folder decides whether something in it can be removed
            os.chmod(p,stat.S_IWRITE|stat.S_IREAD|(stat.S_IEXEC if os.path.isdir(p) else 0)); patient(f,p)
        except OSError: pass
    shutil.rmtree(d,**({'onexc':again} if sys.version_info>=(3,12) else {'onerror':again}))
def sweep(d):
    """working copies that a program left behind when it was cut off: folders with the number of a program that no longer runs, of the organizer with o or os"""
    for e in os.scandir(d) if os.path.isdir(d) else []:
        n=e.name.rstrip('os')
        if n.isdigit() and e.is_dir() and int(n)!=os.getpid() and not alive(int(n)): wipe(e.path)
def damaged(f):
    """a picture that is empty or cut off: these formats have a fixed end"""
    try:
        n=os.path.getsize(f)
        if not n: return True
        if ext(f) not in('.png','.jpg','.jpeg'): return False
        with open(f,'rb') as h:
            end={b'\x89P':b'IEND',b'\xff\xd8':b'\xff\xd9'}.get(h.read(2))          # by its content; the name may be wrong
            if not end: return False
            h.seek(max(0,n-65536)); return end not in h.read()
    except OSError: return True
def inside(p,d): return os.path.normcase(os.path.normpath(p)).startswith(os.path.normcase(os.path.normpath(d))+os.sep)
