"""Asset import engine: unpack, inspect, suggest, organise, convert, file into the library. No page or window in here:

    e = Engine(app, library, shelf, stop, log);  job = e.inspect(path);  job['name'] = ...;  e.run(job)

Everything is built inside a staging folder. The library is only touched by the last step, which moves the finished asset in."""
import base64,bz2,collections,csv,gzip,io,itertools,json,lzma,math,os,re,shutil,stat,subprocess,tarfile,time,urllib.parse,zipfile
from .. import data,libraries,programs,system
from . import kinds,turns
from .base import ARCH,DOC,IMAGE,JUNK,JUNKDIR,ORDER,OTHER,PARTIAL,SCENE,SIDE,Problem,Stopped,damaged,ext,free,inside,md5,slug,state_of,stem,walk,wipe,words,writable
from .kinds import Several
HERE=os.path.dirname(os.path.abspath(__file__)); PARTS={'source','textures','geometry','material','converted','backplates','metadata.json','thumbnail.jpg'}
with open(os.path.join(HERE,'words.json'),encoding='utf-8') as f: WORDS=json.load(f)          # the starter categories
def links(d):
    for r,ds,fs in os.walk(d):
        for f in ds+fs:
            if os.path.islink(os.path.join(r,f)): yield os.path.join(r,f)
COMPLEX='complex_shading'        # the tag of assets with materials that need a closer look; the catalog marks them
NUMBERS=itertools.count(1)       # makes the names of working folders unique
class Engine(kinds.Kind):
    def __init__(s,app,lib,shelf,stop,log):
        """lib: the library's line in the list. shelf: what the organized libraries hold. stop: set to stop the work"""
        s.app=app; s.set=app.settings; s.shelf=shelf; s.stop=stop; s.log=log; s.proc=None; s.drop=[]; s.eye=None; s.sets={}; s.D=s.set['folders']; s.use(lib)
    def use(s,lib):
        """work in this library: its folder and its own downloads folder. What is unpacked waits in there, so that filing an asset is only a move"""
        s.id=lib['id']; s.kind=lib['kind']; s.lib=lib['path']; s.inbox=os.path.join(s.lib,s.set['inbox']); s.stage=os.path.join(s.inbox,'_unpacked',str(os.getpid())); s.gw=s.words_of(s.kind); s.load_library()
    def words_of(s,kind):
        """the categories to suggest and the words that point to them: the starter set, unless it is switched off, and the person's own from categories.json in the data folder"""
        own=data.read(os.path.join(s.app.folder,'categories.json'),{}).get(kind,{})
        if not isinstance(own,dict): raise Problem('categories.json in the data folder is not written as described in the guide')
        return {**(WORDS[kind] if s.set['starter_categories'] else {}),**{str(k):str(v).lower() for k,v in own.items()}}
    # ---- the library as it is now
    def load_library(s,again=False):
        """categories and suggestions come from all libraries of the same kind together, so they stay the same everywhere"""
        A=s.shelf.of(s.kind,again); mine=[a for a in A if a['library']==s.id]; W={}
        for a in A:
            for w in set(words(a['name']))|{x for t in a['tags'] for x in t.split('_')}: W.setdefault(w,collections.Counter())[a['group']]+=1
        s.all,s.assets,s.words=A,mine,W; s.groups=sorted({a['group'] for a in A if a['group']}|set(s.gw)|set(s.empty_groups()),key=str.lower)
    def is_download(s,p):
        """inside a downloads folder: the one of this library, or the one beside the library. Only those are ever emptied"""
        return any(inside(p,d) for d in(s.inbox,os.path.join(os.path.dirname(s.lib),s.set['inbox'])))
    def need(s):
        """what is missing for pictures and USD files, or '' """
        p=programs.found(s.set)['blender']
        if not p['version']: return 'Blender was not found'
        k=programs.packages() if s.kind=='models' else None
        if k and k['missing']: return 'The Python '+('packages ' if len(k['missing'])>1 else 'package ')+' and '.join(k['missing'])+(' are' if len(k['missing'])>1 else ' is')+f" missing (install with: {k['command']})"
        return ''
    def empty_groups(s):
        """category folders with nothing in them yet, such as ones just created"""
        known={a['path'].lower() for a in s.assets}; O=[]
        def go(d,rel):
            try: E=list(os.scandir(d))
            except OSError: return
            if len(rel)>1 and {e.name.lower() for e in E}&PARTS|{x.lower() for k,x in s.D.items() if k!='work'}: return
            D=[e for e in E if e.is_dir() and not e.name.startswith(('_','.','$')) and (rel or e.name.lower()!=s.set['inbox'].lower())]
            if len(rel)>1 and not D: O.append('/'.join(rel))
            for e in D:
                if '/'.join(rel+[e.name]).lower() not in known: go(e.path,rel+[e.name])
        go(s.lib,[]); return O
    def group_path(s,g):
        """a typed category as it will be stored: clean names, spelled like the existing folders, checked"""
        L=[slug(x) for x in g.replace('\\','/').split('/') if slug(x)]
        if not L: raise Problem('Choose a category')
        if len(L)<2 and L[0].lower() not in {a['group'].lower() for a in s.assets}: raise Problem('Choose a subcategory of '+L[0]+', or make a new one')
        for x in L:
            if x.lower() in('con','prn','aux','nul') or re.fullmatch(r'(?i)(com|lpt)\d',x): raise Problem('Windows does not allow the name '+x)
            if x.lower() in PARTS|{y.lower() for y in s.D.values()}: raise Problem(x+' is a folder name inside assets, so it cannot be a category')
        have={}
        for h in s.groups:
            p=h.split('/')
            for i in range(len(p)): have.setdefault('/'.join(p[:i+1]).lower(),'/'.join(p[:i+1]))
        o=''; p=s.lib
        for i,x in enumerate(L):
            q=(o+'/' if o else '')+x; o=have.get(q.lower(),q); p=os.path.join(s.lib,*o.split('/'))
            if os.path.isdir(p) and (i and libraries.is_asset({n.lower() for n in os.listdir(p)},libraries.parts(s.set)) or os.path.exists(os.path.join(p,'metadata.json'))): raise Problem(p+' is itself an asset, so it cannot be a category')
        return o
    def add_group(s,g):
        """create a category (its folder) and return its name"""
        g=s.group_path(g); os.makedirs(os.path.join(s.lib,*g.split('/')),exist_ok=True)
        if g not in s.groups: s.groups=sorted(s.groups+[g],key=str.lower)
        return g
    def hidden(s,g): return any((g.lower()+'/').startswith(x.lower()+'/') for x in s.set['no_preview_groups'])
    def arrived(s):
        """what is complete in the downloads folder. A browser puts x.zip.part or an empty x.zip there while the file is on its way"""
        E=[e for e in os.scandir(s.inbox) if not e.name.startswith(('_','.'))]; N={e.name.lower() for e in E}
        return [e for e in E if not e.name.lower().endswith(PARTIAL) and not any(e.name.lower()+x in N for x in PARTIAL) and (e.is_dir() or e.stat().st_size)]
    def waiting(s):
        """downloads in the inbox"""
        if s.surfaces(): return s.kind_waiting()
        try: L=[e for e in s.arrived() if e.is_dir() or ext(e.name) in ARCH or ext(e.name) in ORDER]
        except OSError: return []
        return [e.path for e in sorted(L,key=lambda e:e.name.lower())]
    # ---- unpack
    def check(s):
        if s.stop.is_set(): raise Stopped()
    def unpack(s,f,to):
        """one archive into the folder `to`"""
        os.makedirs(to,exist_ok=True); s.log('Unpacking '+os.path.basename(f))
        if ext(f)=='.zip':
            try:
                with zipfile.ZipFile(f) as z:
                    I=[i for i in z.infolist() if not i.is_dir()]
                    if sum(i.file_size for i in I)>shutil.disk_usage(to).free*.8: raise Problem('Not enough free space to unpack '+os.path.basename(f))
                    if any(i.flag_bits&1 for i in I): raise Problem(os.path.basename(f)+' needs a password')
                    for i in I:
                        s.check(); q=[re.sub(r'[<>:"|?*\x00-\x1f]','_',x).rstrip(' .') or '_' for x in i.filename.replace('\\','/').split('/') if x not in('','.','..')]
                        if not q: continue
                        o=free(os.path.join(to,*q)); os.makedirs(os.path.dirname(o),exist_ok=True)
                        with z.open(i) as a,open(o,'wb') as b: shutil.copyfileobj(a,b,1<<20)     # also checks each file's checksum
                return
            except (zipfile.BadZipFile,NotImplementedError,OSError) as x: err=str(x)
        else: err=''
        seven=programs.found(s.set)['seven_zip']['path']; tar=system.any_tar()
        if not seven and re.search(r'(?i)\.(tar|t?gz|t?bz2|t?xz)$',f): return s.untar(f,to)
        rar=ext(f)=='.rar'; C=[[seven,'x','-y','-p-','-o'+to,f]] if seven else []
        if rar: C+=system.rar_commands(f,to)
        if tar and (rar or not C): C.append([tar,'-xf',f,'-C',to])
        more='' if system.WINDOWS or not rar else '. On Ubuntu and Debian, .rar files need the package 7zip-rar (p7zip-rar in older versions) or unrar'
        if not C: raise Problem(os.path.basename(f)+' needs 7-Zip. Install it, or choose it on the Settings page'+(more or '.'))
        new,said=not os.listdir(to),[]
        for cmd in C:
            s.check()
            if said and new: wipe(to); os.makedirs(to)
            r=subprocess.run(cmd,capture_output=True,text=True,errors='replace',stdin=subprocess.DEVNULL,creationflags=system.NO_WINDOW,env=system.clean_env()); said+=(r.stderr+'\n'+r.stdout).splitlines()
            if not r.returncode: break
        for p in list(links(to)): os.remove(p)          # a link could lead out of the download
        if r.returncode:                                # a program that knows this kind of file says more than one that does not
            why=lambda x:next((l.strip() for l in said if re.search('(?i)'+x,l)),'')
            known=why('password|not (an? )?rar|crc|checksum|data error|unexpected end|headers error|corrupt|space|disk full')
            raise Problem(f'{os.path.basename(f)} could not be unpacked: '+(known or why("can(not| not|'t) open|unsupported") or err or 'unknown reason')[:200]+('' if known else more))
    def untar(s,f,to):
        """without 7-Zip: only plain files, and only inside `to`"""
        try:
            try: z=tarfile.open(f)
            except tarfile.ReadError:               # one compressed file
                o=os.path.join(to,stem(f)); k={'.gz':gzip,'.bz2':bz2,'.xz':lzma}.get(ext(f))
                if not k: raise
                with k.open(f) as a,open(o,'wb') as b: shutil.copyfileobj(a,b,1<<20)
                return
            with z:
                for i in z:
                    s.check(); q=[re.sub(r'[<>:"|?*\x00-\x1f]','_',x).rstrip(' .') or '_' for x in i.name.replace('\\','/').split('/') if x not in('','.','..')]
                    if not i.isfile() or not q: continue
                    if i.size>shutil.disk_usage(to).free*.8: raise Problem('Not enough free space to unpack '+os.path.basename(f))
                    o=free(os.path.join(to,*q)); os.makedirs(os.path.dirname(o),exist_ok=True)
                    with z.extractfile(i) as a,open(o,'wb') as b: shutil.copyfileobj(a,b,1<<20)
        except (tarfile.TarError,OSError,EOFError,lzma.LZMAError) as x: raise Problem(f'{os.path.basename(f)} could not be unpacked: {x}')
    def unpack_all(s,src,to):
        """a copy of the download with every archive inside it opened, however deep"""
        if os.path.isdir(src):
            s.log('Copying '+os.path.basename(src))
            if sum(map(os.path.getsize,walk(src)))>shutil.disk_usage(s.lib).free*.4: raise Problem('Not enough free space on the drive of the library')
            shutil.copytree(src,to)
        elif ext(src) in ARCH: s.unpack(src,to)
        else: os.makedirs(to); shutil.copy2(src,to)
        note=[]; kept=set()
        for depth in range(12):
            L=[f for f in walk(to) if ext(f) in ARCH and f not in kept and not JUNK.match(os.path.basename(f)) and '__macosx' not in f.lower()]
            if not L: break
            for f in L:
                s.check(); d=free(os.path.join(os.path.dirname(f),stem(f)))
                try: s.unpack(f,d); os.remove(f)
                except Problem as x: note.append(str(x)); s.shut=True; kept.add(f); wipe(d)
        for r,ds,fs in os.walk(to,topdown=False):
            for f in fs:
                if JUNK.match(f): os.remove(os.path.join(r,f))
            if os.path.basename(r).lower() in JUNKDIR: shutil.rmtree(r)
        return note
    # ---- suggestions
    def suggest_name(s,src,main):
        fill=set(WORDS['filler']); best=''
        for t in(stem(src) if os.path.isfile(src) else os.path.basename(src),stem(main) if main else ''):
            w=[x for x in slug(re.sub(r'([a-z])([A-Z])',r'\1_\2',t)).lower().split('_') if x and x not in fill and not re.fullmatch(r'[0-9a-f]{12,}',x)]
            n='_'.join(w[:6])
            if len(n)>2 and not re.fullmatch(r'[\d_]+|scene|untitled|export|mesh',n): best=n; break
        return best or 'new_asset'
    def suggest_group(s,name,files):
        """-> (groups most like this one, best first; whether the first is likely right), from words only"""
        sc=s.group_points(name,files); b=sc.most_common(8); return ([g for g,v in b] or [next(iter(s.gw),'') or next((a['group'] for a in s.all),'') if s.surfaces() else 'Props/Misc' if 'Props/Misc' in s.groups or s.set['starter_categories'] else next(iter(s.groups),'')]),bool(b) and b[0][1]>=2 and (len(b)<2 or b[0][1]>=1.3*b[1][1])
    def see(s,job):
        """the category again, now that there is a picture: words and picture together (vision.py). A category the person chose stays"""
        if s.surfaces() or not s.set['picture_guess'] or not job['preview'] or job['group']!=job.get('guessed'): return
        try:
            from . import vision
            if not s.eye or not s.eye.load(): return
            s.eye.learn([a for a in s.all if not s.hidden(a['group'])],s.check,s.log); p=s.eye.guess(job['preview'])
        except Stopped: raise
        except Exception as x: s.log('Picture guessing did not work: '+str(x)[:150]); return
        if p: job['groups'],job['sure']=vision.combine(s.group_points(job['name'],walk(job['raw'])),p); job['group']=job['guessed']=job['groups'][0]; job['seen_by']='words and picture'; s.retag(job)
    def group_points(s,name,files):
        W=[(w,3.) for w in words(name) if len(w)>1]+[(w,.6) for w in {w for f in files if ext(f) in set(ORDER)|IMAGE for w in words(stem(f)) if len(w)>2}]; sc=collections.Counter(); N=max(1,len(s.all))
        for w,k in W:
            for g,t in s.gw.items():
                if w in t.split(): sc[g]+=k*3
            c=s.words.get(w) or s.words.get(w.rstrip('s'))
            if c and not w.isdigit():
                n=sum(c.values())
                for g,x in c.items(): sc[g]+=k*(x/n)*min(1,math.log(N/n+1)/4)*min(1,.4+x/5)
        return sc
    def suggest_tags(s,group,name):
        from . import tags; return sorted(set(tags.tags(group+'/'+name)))
    def suggest_size(s,group,now):
        """-> (size in metres, why). Common unit mix-ups are put right by comparing with the same group in the library"""
        S=sorted(max(a['width_m'],a['height_m'],a['depth_m']) for a in s.all if a['group']==group and a.get('height_m') is not None)
        S=[x for x in S if x>0]
        if not now or len(S)<4: return now,'as downloaded'
        for g,a,b in(('Sets/Foliage/Trees',.3,100),('Sets/Foliage',.02,3),('Sets/Landscaping',.02,100)):       # a pebble and a cliff are both rocks, so here the group says little about size
            if (group+'/').startswith(g+'/'):
                if a<=now<=b: return now,'as downloaded'
                break
        lo,hi,mid=S[len(S)//10],S[-1-len(S)//10],S[len(S)//2]
        if lo/1.5<=now<=hi*1.5: return now,'as downloaded, fits this group'
        U=[(.01,'centimetres read as metres'),(.001,'millimetres read as metres'),(.0254,'inches read as metres'),(.3048,'feet read as metres'),(100,'100 times too small'),(1000,'1000 times too small'),(.1,'10 times too big'),(10,'10 times too small'),(39.3701,'metres read as inches')]
        for room in(1.2,2.5):
            b=[(abs(math.log(now*k/mid)),now*k,w) for k,w in U if lo/room<=now*k<=hi*room]
            if b: return min(b)[1:]
            if room>2 or lo/2.5<=now<=hi*2.5: break
        return (now,'as downloaded') if lo/2.5<=now<=hi*2.5 else (mid,'typical for this group')
    # ---- Blender
    def blender(s,script,args,env=None,dae=False,idle=1800,awaited=False):
        p=programs.found(s.set); exe=dae and p['blender_for_dae']['path'] or p['blender']['path']
        if not exe: raise Problem('Blender was not found. Choose it on the Settings page.')
        n=os.cpu_count() or 4; use=max(1,n-s.set['threads_left_free']); lg=os.path.join(s.work,script[:-3]+'.log')
        with open(lg,'w') as out:
            s.proc=p=system.start([exe,'-b','-t',str(use),'--factory-startup','--disable-autoexec','-P',os.path.join(HERE,'blender',script),'--']+args,use,out,{'IMPORT_FOLDERS':json.dumps(s.D),**(env or {})},awaited)
            t=0
            while p.poll() is None:
                t+=.2                   # not the clock: the computer may sleep in between
                if s.stop.is_set() or t>idle:
                    p.kill(); p.wait(); s.proc=None; s.check(); raise Problem('Blender took too long and was stopped')
                time.sleep(.2)
        s.proc=None; return open(lg,errors='replace').read()
    def plain(s,t):
        """an error of Blender without the paths of the working folder"""
        return re.sub(r'\s+',' ',re.sub('(?i)'+re.escape(s.stage.replace('\\','/'))+r'/[^\s"\']*/',"",t.replace('\\\\','/').replace('\\','/'))).strip()
    def picture(s,png,jpg):
        from PIL import Image
        im=Image.open(png).convert('RGBA'); b=Image.new('RGBA',im.size,(92,94,98,255)); b.alpha_composite(im); b.convert('RGB').save(jpg,'JPEG',quality=88)
    def look(s,root,asset,model,turn='',save=True):
        """turn: how the model is to stand (turns.py). save=False: nothing is written beside the model.
        thumbnail and measurements; connects loose textures by name and saves that as a .blend in _sort_plan/_fixed_staging"""
        out=os.path.join(s.work,'shots'); os.makedirs(out,exist_ok=True); j=os.path.join(s.work,'look.json')
        for x in(j,j[:-1]+'nl'): 
            if os.path.exists(x): os.remove(x)
        lj=j[:-5]+'.jsonl'
        if os.path.exists(lj): os.remove(lj)
        r=None
        for safe in(0,1):
            json.dump([[asset,[model]]],open(j,'w')); s.blender('thumb.py',[j,out],{'IMPORT_ROOT':root,'TSAFE':str(safe),'IMPORT_DROP':json.dumps(s.drop),'IMPORT_TURN':json.dumps(turns.matrix(turn)) if turn else '','IMPORT_NOSAVE':'' if save else '1'},ext(model)=='.dae')
            r=json.loads(open(lj).read().splitlines()[-1]) if os.path.exists(lj) else dict(ok=False,errs=['Blender closed unexpectedly'])
            r['errs']=[s.plain(x) for x in r.get('errs',[])]
            if r['ok']: r['png']=os.path.join(out,re.sub(r'[\\/]','__',asset)+'.png'); break
        return r
    def retag(s,job):
        """after a new name or category: fresh suggestions, but what was typed or removed by hand stays so"""
        g,n=job['basis']; now=(job['group'],job['name'])
        if now==(g,n) or not job['group'].partition('/')[2] or not job['name']: return False
        old=set(s.suggest_tags(g,n)); mine=[t for t in job['tags'] if t not in old]; gone=old-set(job['tags'])
        job['tags']=list(dict.fromkeys([t for t in s.suggest_tags(*now) if t not in gone]+mine)); job['basis']=now
        if g!=now[0] and job['now'] and abs(job['size']-s.suggest_size(g,job['now'])[0])<=.001*job['size']: job['size'],job['size_why']=s.suggest_size(now[0],job['now'])
        return True
    def others(s,P):
        """models in a plan that are different from the main one (not the same model in another format)"""
        m=next(((r,q) for r,q,w in P if w=='main model'),None)
        if not m: return []
        seen={os.path.splitext(m[1])[0].lower()}; un={slug(stem(x)).lower() for x in m}; O=[]
        for q in sorted((q for _,q,w in P if w=='model' and ext(q) in ORDER),key=lambda f:ORDER.index(ext(f))):
            k=os.path.splitext(q)[0].lower(); o=slug(stem(q)).lower()
            if k not in seen and o not in un: seen.add(k); un.add(o); O.append(q)
        return O
    # ---- step 1: look at a download
    def inspect(s,src):
        s.stop.clear(); src=os.path.normpath(src)
        if not os.path.exists(src): raise Problem('Not found: '+src)
        a=os.path.normcase(src)+os.sep
        if os.path.isdir(src) and (os.path.normcase(s.stage)+os.sep).startswith(a) or os.path.isdir(src) and (os.path.normcase(s.lib)+os.sep).startswith(a): raise Problem('This folder holds the downloads or the library itself. Choose one download inside it.')
        if any(inside(x['path'],src) or os.path.normcase(x['path'])==os.path.normcase(src) for x in s.app.libraries.list): raise Problem('This folder is a library, or holds one. Choose one download inside it.')
        s.shut=False; was=state_of(src); job=s.kind_inspect(src) if s.surfaces() else s.model_inspect(src)
        if state_of(src)!=was: s.discard(job); raise Problem('This download is still changing. Try again when it is complete.')
        job['was']=was; job['shut']=s.shut; job['damaged']=[os.path.basename(f) for f in walk(job['raw']) if ext(f) in IMAGE and damaged(f)]; return job
    def model_inspect(s,src):
        s.load_library(); key=slug(stem(src))[:24]+f'_{next(NUMBERS)}'; s.work=os.path.join(s.stage,key); os.makedirs(s.work); raw=os.path.join(s.work,'raw')
        try:
            notes=s.unpack_all(src,raw); s.portrait(raw,notes); F=sorted(walk(raw)); 
            if not F: raise Problem('The download is empty')
            job=dict(source=src,work=s.work,raw=raw,notes=notes); old,made=s.brought(raw,F); F=[f for f in F if f not in made]; M=s.models(F); job['main']=M[0] if M else ''; job['name']=s.suggest_name(src,job['main']); job['groups'],job['sure']=s.suggest_group(job['name'],F); job['group']=job['guessed']=job['groups'][0]; job['turn']=''; job['roles']=s.roles(job,F); s.take_over(job,old,made)
            job['basis']=(job['group'],job['name']); C=s.credits(F); [job.__setitem__(k,job.get(k) or C.get(k,'')) for k in('author','url','license','note')]; job['extra_models']=False; job['ground']=True; job['usd']='both'; job['rename']=''; job['now']=0; job['size']=0; job['size_why']=''; job['preview']=''
            s.measure(job)
            if old.get('size') and job['now']: job['size'],job['size_why']=old['size'],'as in its library before'
            return job
        except BaseException: wipe(s.work); raise
    # ---- an asset that was finished before, such as one from another computer or a copy of one
    def brought(s,raw,F):
        """-> (its details, the files that were made from its source and will be made again)"""
        L=[f for f in F if os.path.basename(f).lower()=='metadata.json']; top=os.path.dirname(L[0]) if len(L)==1 else ''
        if not top or any(not inside(f,top) for f in F): return {},set()
        try: m=data.read(L[0],{})
        except Problem: return {},set()
        if not isinstance(m.get('tags'),list) or not (m.get('made_by') or m.get('source_file') or m.get('usd')): return {},set()          # somebody else's file of that name
        text=lambda k:m[k].strip()[:5000] if isinstance(m.get(k),str) else ''; S=[m.get(k) for k in('width_m','height_m','depth_m')]; g=text('group')
        o=dict(turn=s.turned(m),name=slug(text('name')).lower(),group=g if re.fullmatch(r'\w+(/\w+)+',g) else '',tags=[slug(t).lower() for t in m['tags'] if isinstance(t,str) and slug(t)],size=max(S) if all(isinstance(x,(int,float)) and 0<x<1e6 for x in S) else 0,origin=text('downloaded_as'),**{k:text(k) for k in('author','url','license','note')})
        U=[v for u in m.get('usd') or [] if isinstance(u,dict) for v in u.values() if isinstance(v,str)] if isinstance(m.get('usd'),list) else []
        here=lambda p:os.path.normcase(os.path.normpath(os.path.join(top,p))); T={here(x) for x in[*U,'metadata.json','thumbnail.jpg','turntable.jpg']}; P=tuple(here(t+'/preview')+os.sep for t in{s.D['textures'],'textures'})
        made={f for f in F if os.path.normcase(f) in T or os.path.normcase(f).startswith(P)}
        if U and not [f for f in F if f not in made and (ext(f) in ORDER or s.surfaces())]: made={L[0]}; o['turn']=''         # nothing but the USD files is left of it: they are the source now
        return o,made
    @staticmethod
    def turned(m):
        """how an asset stands compared with its source file, from its details"""
        try: return turns.clean(m.get('turned') or '')
        except Problem: return ''
    def take_over(s,job,old,made):
        """its name, category, tags and notes stay as they were"""
        rel=lambda f:os.path.relpath(f,job['raw']); job['roles'].update({rel(f):'skip' for f in made})
        if old.get('name'): job['name']=old['name']
        if old.get('group'): job['groups']=[old['group']]+[g for g in job['groups'] if g!=old['group']]; job['group']=job['groups'][0]; job['guessed']=None; job['sure']=True
        job['tags']=old.get('tags') or s.suggest_tags(job['group'],job['name']); job.update({k:old[k] for k in('author','url','license','note') if old.get(k)})
        if old.get('origin'): job['origin']=old['origin']
        if old.get('turn'): job['turn']=old['turn']
        if old: job['notes'].append('This was a finished asset before. Its details are taken over; pictures and USD files are made again.')
    def doubts(s,job):
        """reasons to look before this is imported"""
        O=[]; src=job['source']; at=lambda a:next((x['name'] for x in s.app.libraries.list if x['id']==a['library']),a['library'])+', '+a['path']; b=os.path.basename(src).lower(); plain=set(slug(stem(b)).lower().split('_'))<=set(WORDS['filler'])|{'scene','source','model','models','textures','texture','untitled','archive','download','files','new','folder'}
        a=next((a for a in s.all if inside(src,a['folder']) or os.path.normcase(src)==os.path.normcase(a['folder'])),None)
        if a: O.append(f"This is already an asset: {at(a)}. Importing makes a second one.")
        elif not plain:
            a=next((a for a in s.all if a['origin'] and a['origin'].lower() in(b,job.get('origin','').lower())),None)
            if a: O.append(f"A download with this name was imported before: {at(a)}"+(f", on {a['imported']}" if a['imported'] else '')+'.')
        if job.get('shut'): O.append('A part of the download could not be unpacked.')
        if any(r.lower().endswith(PARTIAL) for r in job['roles']): O.append('A file in this download is still arriving, or its download was broken off.')
        if s.kind=='models' and not job['main']: O.append('There is no model in this download'+('' if any(ext(r) in OTHER for r in job['roles']) else '. Does it belong to another library?'))
        L=job.get('look')
        if L and not L.get('ok'): O.append('The model could not be opened here, so it would get no picture and no USD version. Perhaps the download is damaged.')
        if job.get('damaged'): O.append('Damaged pictures: '+', '.join(job['damaged'][:4])+(' and others' if len(job['damaged'])>4 else ''))
        if job['name']=='new_asset': O.append('No name could be found for it.')
        return O
    def portrait(s,raw,notes):
        """a lone picture named like the model that shows the model itself, cut out on nothing, is no texture: it goes with the working files"""
        F=list(walk(raw)); I=[f for f in F if ext(f) in IMAGE]; M={stem(f).lower() for f in F if ext(f) in ORDER}
        if len(I)!=1 or ext(I[0]) not in('.png','.webp') or stem(I[0]).lower() not in M: return
        try:
            from PIL import Image
            with Image.open(I[0]) as im: q=im.convert('RGBA').getchannel('A').resize((64,64)).tobytes()
        except Exception: return
        on={i for i,v in enumerate(q) if v>127}
        if not on or len(on)>3000 or any(i%64 in(0,63) or i//64 in(0,63) for i in on): return       # reaches the edge: a texture
        L=[next(iter(on))]; seen=set(L)
        while L:
            i=L.pop()
            for k in(i-1,i+1,i-64,i+64,i-65,i-63,i+63,i+65):
                if k in on and k not in seen: seen.add(k); L.append(k)
        if len(seen)<.98*len(on): return       # several islands: a texture layout
        d=os.path.join(os.path.dirname(I[0]),s.D['work']); os.makedirs(d,exist_ok=True); shutil.move(I[0],os.path.join(d,os.path.basename(I[0]))); notes.append(os.path.basename(I[0])+' is a picture of the model, not a texture, so it is kept with the working files.')
    def models(s,F):
        L=[f for f in F if ext(f) in ORDER and os.path.getsize(f)]; return sorted(L,key=lambda f:(ORDER.index(ext(f)),-os.path.getsize(f)))
    def measure(s,job):
        """preview picture and size of the main model"""
        if s.surfaces(): return s.kind_measure(job)
        s.work=job['work']; m=job['main']; job['preview']=''; job['now']=job['size']=0; job['size_why']=''
        if not m: job['notes'].append('No model here that Blender can open, so there will be no USD version.'); return
        if s.need(): job['notes'].append(s.need()+', so there is no picture and only "Copy only" is possible.'); return
        s.log('Looking at '+os.path.basename(m)); kept=job.pop('kept',None); r=s.look(s.work,'raw',m,job.get('turn','')); job['look']={k:v for k,v in r.items() if k!='png'}
        wipe(os.path.join(s.work,'_sort_plan'))
        if not r['ok']: job['notes'].append('The model could not be shown: '+'; '.join(r.get('errs',['unknown reason']))[:300]); return
        p=os.path.join(s.work,'preview.jpg'); s.picture(r['png'],p); job['preview']=p; s.see(job); job['now']=max(r.get('size') or [0]); job['polygons']=r.get('polys')
        job['size'],job['size_why']=kept if kept and kept[0] else s.suggest_size(job['group'],job['now'])
    def shading_note(s,h,usd):
        """a warning about materials that the simple ones made here cannot show completely"""
        n,of=h.get('complex',0),h.get('of',0)
        return f"{n} of {of} material{'s'*(of!=1)} {'has' if n==1 else 'have'} a complex shading graph ({', '.join(h.get('why',[])[:4])})."+(f" The USD materials made here take one texture for each map, so they show {'it' if n==1 else 'them'} only in part. The original stays in {s.D['source']}." if usd in('both','mtlx','usdps') else '')+' Help says what you can do, under Complex materials.' if n else ''
    def credits(s,F):
        """author, web address and licence, when the download says"""
        o=dict(author='',url='',license='')
        for f in F:
            if ext(f)=='.txt' and os.path.getsize(f)<50000 and re.search('licen|readme|credit',os.path.basename(f),re.I):
                t=open(f,encoding='utf-8',errors='replace').read()
                for k,p in(('author',r'(?im)^\W*author:\s*(.+)$'),('url',r'(?im)^\W*source:\s*(https?://\S+)'),('license',r'(?im)^\W*license type:\s*(.+)$')):
                    m=re.search(p,t)
                    if m and not o[k]: o[k]=re.sub(r'\s*\(https?://\S+\)','',m[1]).strip()[:300]
        return o
    # ---- where every file goes
    def roles(s,job,F=None):
        """{path in raw: model | texture | work | info}"""
        F=F or list(walk(job['raw'])); has=any(ext(f) in ORDER or ext(f) in OTHER-SCENE for f in F); R={}
        for f in F:
            e=ext(f); r=os.path.relpath(f,job['raw']); n=os.path.basename(f).lower()
            if r.replace('\\','/').startswith(s.D['work']+'/') or '/'+s.D['work']+'/' in r.replace('\\','/'): k='work'
            elif e in SCENE and has: k='work'
            elif e in ORDER or e in OTHER or e in SIDE: k='model'
            elif e in IMAGE: k='work' if re.search(r'thumb|preview|screenshot|^render',n) else 'texture'
            elif e in DOC: k='info'
            else: k='work'
            R[r]=k
        return R
    def plan(s,job):
        """[(file in raw, place in the asset, what for)]; place '' = dropped because an identical file is kept"""
        if s.surfaces(): return s.kind_plan(job)
        D=s.D; raw=job['raw']; used=set(); O=[]; seen={}; name=job['name']; main=os.path.relpath(job['main'],raw) if job['main'] else ''
        def put(p):
            a,b=os.path.splitext(p); k=2
            while p.lower() in used: p=f'{a}_{k}{b}'; k+=1
            used.add(p.lower()); return p
        top=os.path.commonpath([os.path.dirname(r) or '.' for r in job['roles']]) if all(os.path.dirname(r) for r in job['roles']) else ''
        R=job['roles']; ms=os.path.splitext(main)[0].lower()
        if main: O.append((main,put(D['source']+'/'+name+ext(main)),'main model'))
        for r in sorted(R,key=lambda r:(r.count(os.sep),r.lower())):
            k=R[r]; b=os.path.basename(r)
            if r==main or k=='skip': continue
            if k=='model':
                b=name+ext(r) if main and os.path.splitext(r)[0].lower()==ms and ext(r) not in SIDE else b
                O.append((r,put(D['source']+'/'+b),'model'))
            elif k=='work': O.append((r,put(D['work']+'/'+'/'.join(x for x in os.path.relpath(r,top or '.').replace('\\','/').split('/') if x!=D['work'])),'working file'))
            elif k=='info': O.append((r,put(b),'information'))
        # textures: identical copies once; a .png wins the main folder, the same picture as .jpg goes to a subfolder; different pictures with one name go to a subfolder
        T=[r for r in R if R[r]=='texture']; stems={}; full=lambda r:os.path.join(raw,r); size=collections.Counter(os.path.getsize(full(r)) for r in T)
        H={r:md5(full(r)) if size[os.path.getsize(full(r))]>1 else r for r in T}; copies=collections.Counter((os.path.basename(r).lower(),H[r]) for r in T)
        T.sort(key=lambda r:(ext(r)!='.png',-copies[os.path.basename(r).lower(),H[r]],r.count(os.sep),r.lower()))      # with several pictures of one name, the most repeated is the real one
        for r in T:
            b=os.path.basename(r); h=H[r]
            if (b.lower(),h) in seen: O.append((r,'','identical to '+seen[b.lower(),h])); continue
            st=stem(b).lower(); sub=''
            if st in stems: sub=(ext(b)[1:] if ext(b)!=stems[st] else slug(os.path.basename(os.path.dirname(r))) or 'set_2')+'/'
            else: stems[st]=ext(b)
            q=put(D['textures']+'/'+sub+b); seen[b.lower(),h]=q; O.append((r,q,'texture'))
        return O
    # ---- step 2: build the asset and file it
    def validate(s,job):
        n=job['name']=slug(job['name']).lower()
        if not n: raise Problem('Give the asset a name, with letters from a to z or digits')
        if n in('con','prn','aux','nul') or re.fullmatch(r'(com|lpt)\d',n): raise Problem('Windows does not allow the name '+n)
        if s.renames(job): s.texture_names(job,[])          # a pattern that cannot work is refused here
        g=job['group']=s.group_path(job['group']); job['tags']=list(dict.fromkeys(slug(t).lower() for t in job['tags'] if slug(t)))
        if len(job['tags'])<2: raise Problem('Give at least 2 tags')
        d=os.path.join(s.lib,*g.split('/'),n)
        if os.path.exists(d): raise Problem(f'{g}/{n} is already in the library. Choose another name.')
        return d
    def rewrite(s,job,root,P):
        """point .gltf .obj .mtl .dae at the new file places"""
        raw=job['raw']; new={}; by={}
        keep={q.lower():q for _,q,_ in P if q}
        for r,q,why in P:
            q=q or (why.split('identical to ',1)[1] if 'identical to ' in why else '')
            if q: new[os.path.normcase(r)]=q; by.setdefault(os.path.basename(r).lower(),q)
        def to(r,ref,at):
            """new relative link for `ref` written in raw file r, now at `at`"""
            if re.match(r'(?i)data:|https?:',ref): return ref
            x=urllib.parse.unquote(ref); x=x[8:] if x.lower().startswith('file:///') else x
            k=os.path.normcase(os.path.normpath(os.path.join(os.path.dirname(r),x))); q=new.get(k) or by.get(re.split(r'[\\/]',x)[-1].lower())
            return os.path.relpath(q,os.path.dirname(at)).replace('\\','/') if q else None
        for r,q,_ in P:
            e=ext(q); f=os.path.join(root,q)
            if e=='.gltf':
                d=json.load(open(f,encoding='utf-8-sig'))
                for x in d.get('buffers',[])+d.get('images',[]):
                    if x.get('uri'):
                        n=to(r,x['uri'],q)
                        if n: x['uri']=n if n.startswith('data:') else urllib.parse.quote(n)
                json.dump(d,open(f,'w',encoding='utf-8'),ensure_ascii=False)
            elif e in('.obj','.mtl'):
                pat=re.compile(rb'^(\s*mtllib\s+)(.+?)(\s*)$' if e=='.obj' else rb'(?i)^(\s*(?:map_\w+|bump|disp|decal|refl|norm)\s+(?:-\w+\s+(?:[-\d.]+\s+|on\s+|off\s+|\w\s+)*)*)(.+?)(\s*)$')
                t=f+'.tmp'; ch=0
                with open(f,'rb') as a,open(t,'wb') as b:
                    for l in a:
                        if (e=='.mtl' or l[:7].lower().strip()==b'mtllib'):
                            m=pat.match(l)
                            if m:
                                n=to(r,m[2].decode('utf-8','replace'),q)
                                if n: l=m[1]+n.encode()+m[3]; ch=1
                        b.write(l)
                os.replace(t,f) if ch else os.remove(t)
            elif e=='.dae':
                t=open(f,encoding='utf-8',errors='surrogateescape').read()
                u=re.sub(r'(<init_from>)([^<]+)(</init_from>)',lambda m:m[1]+(to(r,m[2].strip(),q) if '.' in m[2] and to(r,m[2].strip(),q) else m[2])+m[3],t)
                if u!=t: open(f,'w',encoding='utf-8',errors='surrogateescape').write(u)
    def run(s,job,step=lambda i,n,t:None):
        """build, convert, check and file. Returns the asset's folder"""
        s.stop.clear()
        if s.surfaces(): return s.kind_run(job,step)
        dst=s.validate(job); s.work=job['work']; s.drop=job.get('drop',[]);      # drop: names of objects that are not part of the model
        D=s.D; g=job['group']; n=job['name']; N=9; warn=[]
        step(0,N,'Arranging the files'); lib=os.path.join(s.work,'lib'); wipe(lib); wipe(os.path.join(s.work,'_sort_plan')); A=os.path.join(lib,*g.split('/'),n); os.makedirs(A); P=s.plan(job)
        for r,q,_ in P:
            s.check()
            if q: o=os.path.join(A,q); os.makedirs(os.path.dirname(o),exist_ok=True); shutil.copy2(os.path.join(job['raw'],r),o); writable(o)
        s.rewrite(job,A,P); a=os.path.relpath(A,lib); main=next((os.path.join(A,q) for r,q,w in P if w=='main model'),''); hide=s.hidden(g); info={}; R=[]; copy_=job.get('usd')=='copy'; able=not s.need()
        if not copy_ and not able: raise Problem(s.need()+'. Without it, choose Copy only.')
        if able and main and (ext(main).startswith('.usd') or ext(main)=='.blend'): s.relink(A,warn)       # picture links first, so that Blender finds the file's own materials complete
        if copy_:
            if main and not hide and able:
                main=os.path.normpath(main); step(1,N,'Taking the picture'); r=job.get('look') or {}
                if r.get('ok') and job.get('preview') and os.path.exists(job['preview']): info=r; shutil.copyfile(job['preview'],os.path.join(A,'thumbnail.jpg'))
                else:
                    r=s.look(lib,a,main,job.get('turn','')); wipe(os.path.join(lib,'_sort_plan'))
                    if r['ok']: info=r; s.picture(r['png'],os.path.join(A,'thumbnail.jpg'))
                    else: warn.append('No picture: '+'; '.join(r.get('errs',['unknown reason']))[:300])
        elif main and not hide:
            main=os.path.normpath(main); step(1,N,'Connecting textures and taking the picture'); r=s.look(lib,a,main,job.get('turn',''))
            if r['ok']:
                info=r; s.picture(r['png'],os.path.join(A,'thumbnail.jpg')); st=os.path.join(lib,'_sort_plan','_fixed_staging')
                if r.get('staged'):       # textures were connected: keep that as a .blend and use it from here on
                    b=os.path.join(st,r['staged']); t=os.path.join(lib,r['staged']); os.replace(b,t); main=os.path.normpath(t)
            else: warn.append('No picture: '+'; '.join(r.get('errs',['unknown reason']))[:300])
            wipe(os.path.join(lib,'_sort_plan'))
            J=[[a,main,os.path.join(A,D['geometry'],n+'.usd')]]
            if job.get('extra_models'):
                for q in s.others(P): J.append([a,os.path.normpath(os.path.join(A,q)),os.path.join(A,D['geometry'],slug(stem(q)).lower()+'.usd')])
            step(2,N,'Making the USD files'); R=s.convert(lib,J,job,warn)
            if R:
                step(3,N,'Making small preview textures'); from . import prev
                for x in {tuple(x) for r in R for x in r.get('prev',[])}: s.check(); prev.go(list(x))
                step(4,N,'Sampling colours onto the geometry'); s.colour(lib,R)
        elif not main: warn.append('No USD version: Blender cannot open this kind of model')
        if able: s.relink(A,warn)
        step(5,N,'Looking for animation'); job['moves']=s.motion(A,main,warn) if able else (set(),None)
        if R and not hide: step(6,N,'Turning the model for the turntable'); s.turntable(lib,a,n,A,warn)
        step(7,N,'Writing the information and checking'); P=s.finish(job,A,P,warn); m=s.metadata(job,A,info,R,main); bad=s.verify(A,m,P,R)
        if (info.get('shading') or {}).get('complex'): warn.append(s.shading_note(info['shading'],job.get('usd') if R else 'copy'))
        if bad: raise Problem('The finished asset did not pass its check, so nothing was added: '+'; '.join(bad[:4]))
        s.check(); step(8,N,'Filing it in the library'); s.file_it(job,A,dst,warn)
        if job.get('recycle') and s.is_download(job['source']) and os.path.exists(job['source']): s.clear([job['source']],job,warn)
        step(N,N,'Done'); job['warnings']=warn; return dst
    def clear(s,L,job,warn):
        """the imported download into the Recycle Bin, unless something was added to it since it was looked at"""
        if job.get('was') is not None and state_of(job['source'])!=job['was']: warn.append('The download changed after it was looked at, so it stays where it is.')
        elif not s.binned(L): warn.append('The download could not be moved to the '+system.TRASH+', so it stays where it is.')
    def binned(s,L):
        try: return system.trash(L)
        except Exception: s.app.trouble('moving a download to the '+system.TRASH); return False
    # ---- what to make, and names for the textures
    def renames(s,job): return bool(job.get('rename')) and s.kind!='hdri' and job.get('type') not in('sequence','unreal','substance')
    def texture_names(s,job,F,known={}):
        """{file in textures/: new name} for the files F. known: {file: (map, material)} from the finished materials"""
        from . import texnames
        if not s.renames(job): return {}
        L=(job.get('look') or {}).get('uses') or {}; U={f:tuple(L[os.path.basename(f).lower()]) for f in F if os.path.basename(f).lower() in L}
        try: return texnames.names(F,job['rename'],job['name'],{**U,**known},s.set['map_names'])
        except ValueError as x: raise Problem('Texture names: '+str(x))
    def named(s,job,P):
        """a plan as it will be after renaming"""
        t=s.D['textures']+'/'; N=s.texture_names(job,[q[len(t):] for _,q,_ in P if q.startswith(t)]); return [(r,t+N.get(q[len(t):],q[len(t):]) if q.startswith(t) else q,w) for r,q,w in P]
    def finish(s,job,A,P,warn):
        """leave out the USD parts that were not asked for, then rename the textures. Returns the plan with the new names"""
        from . import texnames
        t=s.D['textures']+'/'; u=job.get('usd') or 'both'; keep={'both':('mtlx','usdps'),'mtlx':('mtlx',),'usdps':('usdps',)}.get(u,()); U=texnames.uses(A,s.D) if s.renames(job) else {}
        if u!='both' and s.kind=='hdri':
            f=os.path.join(A,job['name']+'.usda')
            if os.path.exists(f): os.remove(f)
        elif u!='both':
            M=os.path.join(A,s.D['material']); had=0; left=0
            for f in os.listdir(M) if os.path.isdir(M) else []:
                k=next((k for k in('mtlx','usdps') if f.endswith(f'_{k}.usda')),'')
                if k: had+=1
                if k in keep: left+=1
                elif k: os.remove(os.path.join(M,f))
            if had and keep and not left: warn.append('This material could only be made as '+('USD Preview Surface' if u=='mtlx' else 'MaterialX')+', so it has no USD')
            for f in os.listdir(A):
                f=os.path.join(A,f)
                if ext(f)!='.usda' or os.path.relpath(f,A).replace('\\','/') in {q for _,q,_ in P}: continue
                x=open(f,encoding='utf-8',newline='').read()
                def cut(m):
                    L=[y for y in re.findall(r'@[^@]+@',m[0]) if '/'+s.D['material']+'/' not in y or any(y.endswith(f'_{k}.usda@') for k in keep)]
                    return f"{m[1]}references = "+(L[0] if len(L)==1 else '[\n'+',\n'.join(m[1]+'    '+y for y in L)+'\n'+m[1]+']')+'\n' if L else ''
                y=re.sub(r'(?m)^([ \t]*)(?:prepend )?references = (?:\[[^\]]*\]|@[^@]+@)[ \t]*\r?\n',cut,x)
                if s.surfaces() and not re.search(r'references = ',y): os.remove(f)
                elif y!=x: open(f,'w',encoding='utf-8',newline='').write(y)
            if 'usdps' not in keep: wipe(os.path.join(A,t,'preview'))
            if u=='geo':          # pictures that were only taken out of the model for its materials
                own={q.lower() for _,q,_ in P}
                for f in texnames.textures(A,s.D):
                    if (t+f).lower() not in own: os.remove(os.path.join(A,t,f))
            for d in(M,os.path.join(A,t)):
                for r,_,_ in list(os.walk(d,topdown=False)):
                    try: os.rmdir(r)
                    except OSError: pass
        if not s.renames(job): return P
        N=s.texture_names(job,texnames.textures(A,s.D),U); R,left=texnames.apply(A,N,s.D); job['renamed']={t+b:t+a for a,b in N.items() if a!=b}
        if not job['renamed']: return P
        s.relink(A,warn,R)
        if left: warn.append(f"{', '.join(map(os.path.basename,left[:4]))} still ask{'s'*(len(left)==1)} for the old texture names, because this kind of file cannot be corrected here. metadata.json lists the old name of every texture")
        return [(r,t+N.get(q[len(t):],q[len(t):]) if q.startswith(t) else q,w) for r,q,w in P]
    def into_place(s,A,dst):
        os.makedirs(os.path.dirname(dst),exist_ok=True)
        if os.path.exists(dst): raise Problem(dst+' appeared in the meantime')
        try: system.patient(os.rename,A,dst)
        except OSError:           # staging on another drive
            t=os.path.join(os.path.dirname(dst),'_'+os.path.basename(dst)+'.part')          # with _ in front nothing takes it for an asset
            try: shutil.copytree(A,t); system.patient(os.rename,t,dst)
            except BaseException: wipe(t); raise
    def file_it(s,job,A,dst,warn):
        """the finished folder into the library, and a line in the log"""
        with s.app.libraries.hold([s.id]): s.into_place(A,dst)
        lg=os.path.join(s.app.folder,'import-log.csv'); new=not os.path.exists(lg)
        try: f=open(lg,'a',newline='',encoding='utf-8-sig' if new else 'utf-8')
        except OSError: warn.append('import-log.csv could not be written. Is it open in another program?'); f=open(os.devnull,'w',encoding='utf-8')          # the asset is filed all the same
        with f: csv.writer(f).writerow([time.strftime('%Y-%m-%d %H:%M'),job['source'],dst,'; '.join(warn)])
        s.shelf.add(s.id,dst); s.load_library()
        wipe(s.work)
    def convert(s,lib,J,job,warn):
        j=os.path.join(s.work,'usd.json'); os.makedirs(os.path.join(s.work,'utmp'),exist_ok=True); env={'IMPORT_ROOT':lib,'IMPORT_DROP':json.dumps(s.drop),'IMPORT_GROUND':'1' if job.get('ground',True) else '0','IMPORT_TURN':json.dumps(turns.matrix(job['turn'])) if job.get('turn') else ''}; lj=j[:-5]+'.jsonl'      # ground: lowest point to height 0, otherwise height 0 of the file is kept
        if job.get('now') and job.get('size'): env['IMPORT_SCALE']=json.dumps(dict(now=job['now'],new=job['size']))
        R={}
        for safe in('0','1'):
            L=[x for x in J if not R.get(x[2],{}).get('ok')]
            if not L: break
            for dae in(0,1):
                K=[x for x in L if (ext(x[1])=='.dae')==bool(dae)]
                if not K: continue
                if os.path.exists(lj): os.remove(lj)
                json.dump(K,open(j,'w')); s.blender('usdy.py',[j],{**env,'TSAFE':safe},bool(dae))
                for l in open(lj) if os.path.exists(lj) else []: r=json.loads(l); R[r['out']]=r
        for x in J:
            if not R.get(x[2],{}).get('ok'): warn.append('No USD for '+os.path.basename(x[1])+': '+s.plain(R.get(x[2],{}).get('err','Blender closed unexpectedly')))
        return [r for r in R.values() if r['ok']]
    def colour(s,lib,R):
        t=os.path.join(s.work,'col')
        with open(t+'.result.jsonl','w') as f: f.writelines(json.dumps(r)+'\n' for r in R)
        s.blender('dcol.py',[t],{'IMPORT_ROOT':lib}); L=[json.loads(l) for l in open(t+'.dcol0.jsonl')] if os.path.exists(t+'.dcol0.jsonl') else []
        b=[r for r in L if not r['ok']]
        if b or len(L)!=len(R): raise Problem('Colour sampling failed: '+(b[0]['err'][-200:] if b else 'Blender closed unexpectedly'))
        for r in R:
            o=r['out']; c=os.path.join(os.path.dirname(os.path.dirname(o)),stem(o)+'.usda'); x=open(c,encoding='utf-8',newline='').read(); a,b=(f"@./{s.D['geometry']}/{stem(o)}{z}.usd@" for z in('','_geo'))
            if x.count(a)!=1: raise Problem('Unexpected content in '+os.path.basename(c))
            os.replace(o,o[:-4]+'_geo.usd'); open(c,'w',encoding='utf-8',newline='').write(x.replace(a,b))
    def motion(s,A,main,warn):
        """which source files really move: (tags, animation entry)"""
        from . import animation; F=[f for f in walk(os.path.join(A,s.D['source'])) if ext(f) in animation.KINDS]
        if not F: return set(),None
        j=os.path.join(s.work,'motion.txt'); o=j+'.out'
        if os.path.exists(o): os.remove(o)
        p=[os.path.normpath(os.path.join(A,s.D['source'],f)) for f in F]
        with open(j,'w',encoding='utf-8') as f: f.write('\n'.join(p))
        s.blender('motion.py',[j]); R=[json.loads(l) for l in open(o,encoding='utf-8')] if os.path.exists(o) else []; bad=[r for r in R if r.get('err')]
        if bad or len(R)<len(p): warn.append('Could not check every file for animation: '+', '.join([os.path.basename(r['f']) for r in bad] or ['Blender closed unexpectedly'])[:200])
        for r in R: r['f']=os.path.relpath(r['f'],A).replace('\\','/')
        return animation.summary(R,s.D['source']+'/'+os.path.basename(main) if main else '')
    def relink(s,A,warn,names=None):
        """names: {old path: new path} of renamed pictures. Blender scenes and USD files: point pictures that lost their place at the files in textures/"""
        F=[os.path.normpath(os.path.join(A,s.D['source'],f)) for f in walk(os.path.join(A,s.D['source'])) if ext(f) in('.blend','.usd','.usda','.usdc')]
        if not F: return
        j=os.path.join(s.work,'relink.json'); lj=j+'l'
        if os.path.exists(lj): os.remove(lj)
        json.dump([[A,f,names or {}] for f in F],open(j,'w',encoding='utf-8')); s.blender('relink.py',[j]); R=[json.loads(l) for l in open(lj,encoding='utf-8')] if os.path.exists(lj) else []
        if len(R)<len(F) or any(r.get('err') for r in R): warn.append('Could not check the picture links of every Blender or USD file')
    def sides(s,lib,a,file):
        """one picture with every way the model can stand: a row for each of turns.UPS, a column for each of turns.FRONTS"""
        j=os.path.join(s.work,'sides.json'); o=os.path.join(s.work,'sides'); lj=j[:-5]+'.jsonl'; os.makedirs(o,exist_ok=True); r={}
        for safe in '01':
            if os.path.exists(lj): os.remove(lj)
            with open(j,'w') as f: json.dump([[a,[file]]],f)
            s.blender('turn.py',[j,o],{'IMPORT_ROOT':lib,'APP':os.path.join(HERE,'blender'),'TSAFE':safe,'SIDES':json.dumps([[turns.matrix(u+' '+f) for f in turns.FRONTS] for u in turns.UPS])},ext(file)=='.dae',300,True)
            r=json.loads(open(lj).read().splitlines()[-1]) if os.path.exists(lj) else dict(ok=False,errs=['Blender closed unexpectedly'])
            if r['ok']: break
        if not r['ok']: raise Problem('No pictures could be made: '+s.plain('; '.join(r.get('errs',[])))[:200])
        from PIL import Image
        b=io.BytesIO()
        with Image.open(r['png']) as im: im.convert('RGB').save(b,'JPEG',quality=84)
        return dict(sheet='data:image/jpeg;base64,'+base64.b64encode(b.getvalue()).decode(),ups=list(turns.UPS),fronts=list(turns.FRONTS))
    def shadings(s,F,tell=lambda n:None):
        """{file: what shading.py found, or a text why not}. Many files in one run of Blender; one that brings it down is left out of the next run"""
        O={}; j=os.path.join(s.work,'shading.json'); L=list(F)
        while L:
            if os.path.exists(j+'l'): os.remove(j+'l')
            with open(j,'w',encoding='utf-8') as f: json.dump(L[:40],f)
            s.blender('shading.py',[j]); n=0
            for l in open(j+'l',encoding='utf-8') if os.path.exists(j+'l') else []: r=json.loads(l); O[r['f']]=r.get('shading') or r.get('err') or 'It could not be read'; n+=1
            if n<len(L[:40]): O[L[n]]='Blender closed unexpectedly'
            L=[f for f in L if f not in O]; tell(len(O))
        return O
    def turntable(s,lib,a,n,A,warn):
        """8 views around the model, side by side in turntable.jpg"""
        j=os.path.join(s.work,'turn.json'); o=os.path.join(s.work,'turns'); lj=j[:-5]+'.jsonl'; os.makedirs(o,exist_ok=True)
        if os.path.exists(lj): os.remove(lj)
        json.dump([[a,[os.path.join(A,n+'.usda')]]],open(j,'w')); s.blender('turn.py',[j,o],{'IMPORT_ROOT':lib,'APP':os.path.join(HERE,'blender')}); r=json.loads(open(lj).read().splitlines()[-1]) if os.path.exists(lj) else dict(ok=False,errs=['Blender closed unexpectedly'])
        if not r['ok']: warn.append('No turntable: '+'; '.join(r.get('errs',[]))[:200]); return
        from PIL import Image
        with Image.open(r['png']) as im: im.convert('RGB').save(os.path.join(A,'turntable.jpg'),quality=80,optimize=True,progressive=True)
    def metadata(s,job,A,info,R,main):
        t=set(job['tags']); q=info.get('polys') or 0; F=list(walk(A)); has=any(ext(f) in IMAGE for f in walk(os.path.join(A,s.D['textures'])))
        tx='unknown' if not info else 'plain' if not info.get('tex') else 'textured' if len(info.get('bare',[]))<=info.get('mats',0)*.5 else 'partly'
        t|={'textured':{'textured'},'partly':{'textured'},'plain':{'untextured'}}.get(tx,set())|({'low_poly'} if 0<q<5000 else {'high_poly'} if q>500000 else set())|job.get('moves',(set(),))[0]|({COMPLEX} if (info.get('shading') or {}).get('complex') else set()); n=job['name']
        m=dict(name=n,group=job['group'],path=job['group']+'/'+n,tags=sorted(t),formats=sorted({ext(f)[1:] for f in walk(os.path.join(A,s.D['source'])) if ext(f) in set(ORDER)|OTHER}),polygons=info.get('polys'),textures=tx,note=job.get('note',''),thumbnail='thumbnail.jpg' if os.path.exists(os.path.join(A,'thumbnail.jpg')) else '')
        for k in('author','url','license'):
            if job.get(k): m[k]=job[k]
        r=next((r for r in R if stem(r['out'])==n),None)
        if r: b=r['bake']; w=[round(h-l,5) for l,h in zip(b['lo'],b['hi'])]; m.update(width_m=w[0],height_m=w[1],depth_m=w[2],scale_applied=round(b['scale'],8))
        if r and not job.get('ground',True) and b['lo'][1]<-1e-4: m['below_ground_m']=round(-b['lo'][1],5)
        if main: m['source_file']=s.D['source']+'/'+os.path.basename(main)
        if job.get('moves') and job['moves'][1]: m['animation']=job['moves'][1]
        if R: m['usd']=[{k:v for k,v in dict(composed=x+'.usda',geometry=s.D['geometry']+'/'+x+'_geo.usd',preview_material=s.D['material']+'/'+x+'_usdps.usda',materialx=s.D['material']+'/'+x+'_mtlx.usda').items() if k in('composed','geometry') or job.get('usd','both') in('both',{'preview_material':'usdps','materialx':'mtlx'}[k])} for x in sorted((stem(r['out']) for r in R),key=lambda x:(x!=n,x))]
        if job.get('renamed'): m['renamed_textures']=job['renamed']
        if job.get('turn'): m['turned']=job['turn']
        if info.get('shading'): m['shading']=info['shading']
        m['imported']=time.strftime('%Y-%m-%d'); m['downloaded_as']=job.get('origin') or os.path.basename(job['source']); m['made_by']='cgLib Manager'
        with open(os.path.join(A,'metadata.json'),'w',encoding='utf-8') as f: json.dump(m,f,ensure_ascii=False,indent=2)
        return m
    def verify(s,A,m,P,R):
        """every file arrived, every link inside the USD files works"""
        bad=[]
        for r,q,_ in P:
            if q and not os.path.isfile(os.path.join(A,q)): bad.append(q+' is missing')
        for u in m.get('usd',[]):
            for v in u.values():
                f=os.path.join(A,v)
                if not os.path.isfile(f): bad.append(v+' is missing'); continue
                if v.endswith('.usda'):
                    for x in re.findall(r'@([^@\n]+)@',open(f,encoding='utf-8').read()):
                        if '<UDIM>' in x: continue
                        if not os.path.exists(os.path.join(os.path.dirname(f),x)): bad.append(f'{v} points to {x}, which is missing')
        return bad
    def discard(s,job): wipe(job['work'])
