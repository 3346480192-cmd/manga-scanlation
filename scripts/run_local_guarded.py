"""Task-local launcher: no secret config or external sockets; no repository edits."""
import os, sys, runpy, pathlib, time, json
from contextlib import contextmanager, nullcontext
import errno
import tempfile

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

skill_scripts=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(skill_scripts))
from scanlation_runtime import engine_root
repo=engine_root()
config=pathlib.Path(sys.argv[sys.argv.index('--config')+1]).resolve()
evidence=config.parent.parent/'evidence'
evidence.mkdir(parents=True,exist_ok=True)
log=evidence/'guard.jsonl'
def record(event,detail):
    with log.open('a',encoding='utf-8') as f: f.write(json.dumps({'time':time.time(),'event':event,'detail':detail},ensure_ascii=False)+'\n')

def resolve_gpu_lock(value):
    path = pathlib.Path(value).resolve()
    root = repo.resolve()
    # Windows can give the same directory different absolute names (e.g. an
    # extended-length path). Check directory identity for those aliases too.
    if path.is_relative_to(root) or (
            root.is_dir() and any(parent.is_dir() and parent.samefile(root)
                                  for parent in (path, *path.parents))):
        raise PermissionError('GPU lock must be outside the engine repository')
    return path


@contextmanager
def gpu_lock(path):
    with path.open('a+b', buffering=0) as lock_file:
        fd = lock_file.fileno()
        started = time.perf_counter()
        if os.name == 'nt':
            while True:
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if (error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK)
                            and getattr(error, 'winerror', None) not in (32, 33)):
                        raise
                    time.sleep(0.2)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            record('gpu_lock_wait_seconds', round(time.perf_counter() - started, 3))
            yield
        finally:
            if os.name == 'nt':
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)


def audit(event,args):
    if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
        p=os.fsdecode(args[0]).replace('\\','/').lower()
        if p.endswith('/.env') or p=='.env' or p.endswith('/config/config.json'):
            record('blocked_file_read',p)
            raise FileNotFoundError('Task policy: protected configuration is unavailable')
        mode=args[1] or ''
        flags=args[2] if len(args)>2 else 0
        writing=any(c in mode for c in 'wax+') or bool(flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
        if writing:
            absolute=str(pathlib.Path(os.fsdecode(args[0])).resolve()).replace('\\','/').lower()
            root=str(repo).replace('\\','/').lower()+'/'
            if absolute.startswith(root) and not any(absolute.startswith(root+d) for d in ('models/','result/')):
                record('blocked_repository_write',absolute)
                raise PermissionError('Task policy: repository writes restricted to generated models/result')
    elif event=='socket.connect':
        address=args[1]
        if isinstance(address,tuple) and str(address[0]) not in ('127.0.0.1','::1','localhost'):
            record('blocked_external_connection',str(address))
            raise PermissionError('Task policy: external connections disabled')
sys.addaudithook(audit)
from page_evidence import geometry_key, verified_boxes
from scanlation_helper import atomic_json
settings=json.loads(config.read_text(encoding='utf-8-sig'))
assert settings.get('translator',{}).get('translator')=='none', 'Only translator=none is allowed'
assert settings.get('ocr',{}).get('ocr') in ('48px','mocr'), 'Only local OCR is allowed'
assert settings.get('ocr',{}).get('secondary_ocr','mocr') in ('48px','mocr','none',None), 'Only local secondary OCR is allowed'
assert settings.get('render',{}).get('renderer')=='default', 'Only local renderer is allowed'
assert settings.get('colorizer',{}).get('colorizer')=='none', 'Colorizer must be disabled'
assert settings.get('cli',{}).get('export_from_local_json') is False, 'Explicit workflow isolation required'
os.environ['PYTHONUTF8']='1'
os.environ['HF_HUB_OFFLINE']='1'
os.environ['TRANSFORMERS_OFFLINE']='1'
os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
os.environ['PYTHONDONTWRITEBYTECODE']='1'
sys.dont_write_bytecode=True
# Avoid dotenv discovery/loading entirely, including implicit entry-point initialization.
import dotenv
dotenv.load_dotenv=lambda *a,**kw:False
dotenv.find_dotenv=lambda *a,**kw:''
dotenv.dotenv_values=lambda *a,**kw:{}
lock_path = None
lock_override = os.environ.get('SCANLATION_GPU_LOCK')
if lock_override:
    lock_path = resolve_gpu_lock(lock_override)
    # Recursive exports start their local child in the engine directory.
    os.environ['SCANLATION_GPU_LOCK'] = str(lock_path)

engine_guard = nullcontext()
skip_lock = {'-h', '--help', '--describe-config', '--describe-export', '--export-existing'}
if sys.argv[1:2] == ['local'] and skip_lock.isdisjoint(sys.argv[2:]):
    if lock_path is None:
        lock_path = resolve_gpu_lock(pathlib.Path(tempfile.gettempdir()) / 'manga-scanlation-gpu.lock')
    engine_guard = gpu_lock(lock_path)

sys.path.insert(0,str(repo)); os.chdir(repo)
# Capture renderer-produced geometry without inspecting or changing repository source.
from manga_translator.utils import TextBlock as RuntimeTextBlock
rendered_blocks=[]
original_setattr=RuntimeTextBlock.__setattr__
def capture_geometry(self,name,value):
    original_setattr(self,name,value)
    if name=='dst_points' and not any(b is self for b in rendered_blocks): rendered_blocks.append(self)
RuntimeTextBlock.__setattr__=capture_geometry

original_to_dict = RuntimeTextBlock.to_dict


def serialize_with_center(self):
    data = original_to_dict(self)
    # Keep the placement override while retaining the engine's serialized OCR lines.
    center = getattr(self, "_center_override", None)
    if center is not None:
        data["center"] = [float(coordinate) for coordinate in center]
    return data


RuntimeTextBlock.to_dict = serialize_with_center

if '--export-existing' in sys.argv:
    import inspect, numpy as np, base64, io
    from PIL import Image
    from manga_translator.utils import TextBlock, Context
    from manga_translator.utils.photoshop_export import photoshop_export, get_psd_output_path
    index=sys.argv.index('--export-existing')+1
    image=pathlib.Path(sys.argv[index]).resolve()
    work=image.parent/'manga_translator_work'
    data=json.loads((work/'json'/f'{image.stem}_translations.json').read_text(encoding='utf-8'))
    body=data if 'regions' in data else next(iter(data.values()))
    geometry_path=evidence/(image.stem+'-render-geometry.json')
    def load_boxes():
        return verified_boxes(json.loads(geometry_path.read_text(encoding='utf8')),image,config)
    try:
        boxes=load_boxes()
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        import subprocess
        with tempfile.TemporaryDirectory(dir=evidence) as tmp:
            geometry_path.unlink(missing_ok=True)
            subprocess.run([sys.executable,'-B','-X','utf8','-I',str(skill_scripts/'run_local_guarded.py'),'local','-i',str(image),'-o',tmp,'--config',str(config),'-v'],check=True)
            if not any(p.is_file() and p.stem==image.stem for p in pathlib.Path(tmp).rglob('*')):
                raise RuntimeError("Single-page render produced no image")
        boxes=load_boxes()
        data=json.loads((work/'json'/f'{image.stem}_translations.json').read_text(encoding='utf8'))
        body=data if 'regions' in data else next(iter(data.values()))
    rr=[]; params=inspect.signature(TextBlock).parameters
    for r in body['regions']:
        kw={k:v for k,v in r.items() if k in params and k!='kwargs'}
        kw.update(lines=np.array(r['lines']),fg_color=r.get('fg_colors',[0,0,0]),bg_color=r.get('bg_colors',[255,255,255]),default_stroke_width=r.get('stroke_width',0.07))
        tb=TextBlock(**kw)
        if 'render_box_rect_local' in r: tb.render_box_rect_local=r['render_box_rect_local']
        tb.dst_points=np.array(boxes[len(rr)]['dst_points'])
        rr.append(tb)
    original=Image.open(image).convert('RGB'); clean=Image.open(next((work/'inpainted').glob(image.stem+'_inpainted.*'))).convert('RGB')
    mask=np.array(Image.open(io.BytesIO(base64.b64decode(body['mask_raw']))).convert('L'))
    ctx=Context(input=original,img_rgb=np.array(original),img_inpainted=np.array(clean),inpainted=np.array(clean),mask=mask,mask_raw=mask,text_regions=rr,result=clean)
    target=get_psd_output_path(str(image))
    result=photoshop_export(target,ctx,default_font='MicrosoftYaHei',image_path=str(image),verbose=True,script_only=settings['cli'].get('psd_script_only',False))
    record('psd_export',{'image':str(image),'target':target,'result':str(result)})
    print('PSD_EXPORT',target,str(result)); sys.exit(0)
if '--describe-export' in sys.argv:
    import inspect
    from manga_translator.utils import photoshop_export
    for name in dir(photoshop_export):
        obj=getattr(photoshop_export,name)
        if not name.startswith('_') and inspect.isfunction(obj): print(name,str(inspect.signature(obj)))
    from manga_translator.utils import TextBlock, Context
    print('TextBlock',inspect.signature(TextBlock)); print('Context',inspect.signature(Context))
    from manga_translator import MangaTranslator
    for name in dir(MangaTranslator):
        obj=getattr(MangaTranslator,name)
        if 'translate' in name and inspect.isfunction(obj): print(name,str(inspect.signature(obj)))
    sys.exit(0)
if '--describe-config' in sys.argv:
    from manga_translator.config import Config
    schema=Config.model_json_schema()
    def walk(value,path=''):
        if isinstance(value,dict):
            for key,val in value.items():
                if any(s in key.lower() for s in ('psd','export','font_scal','balloon')): print(path+'/'+key,json.dumps(val,ensure_ascii=False))
                else: walk(val,path+'/'+key)
    walk(schema)
    sys.exit(0)
if sys.argv[1:2] == ['local'] and settings['cli'].get('load_text'):
    from manga_translator import rendering

    engine_layout_anchor = rendering._resolve_layout_anchor_mode

    def reviewed_layout_anchor(*, apply_bubble_centering, skip_font_scaling=False):
        # Center the fitted block on its reviewed box; column alignment is separate.
        if not (apply_bubble_centering or skip_font_scaling):
            return 'center_box'
        return engine_layout_anchor(apply_bubble_centering=apply_bubble_centering,
                                    skip_font_scaling=skip_font_scaling)

    rendering._resolve_layout_anchor_mode = reviewed_layout_anchor

sys.argv=['manga_translator']+sys.argv[1:]
with engine_guard:
    start=time.perf_counter(); record('start',sys.argv)
    input_file=pathlib.Path(sys.argv[sys.argv.index('-i')+1]) if '-i' in sys.argv else None
    before=[]
    if settings['cli'].get('load_text') and input_file and input_file.is_file():
        from scanlation_helper import regions, read_json, project
        (evidence/(input_file.stem+'-render-geometry.json')).unlink(missing_ok=True)
        before=regions(read_json(project(input_file)))
    try:
        runpy.run_module('manga_translator',run_name='__main__')
    finally:
        if rendered_blocks and settings.get("cli",{}).get("load_text") and sys.exc_info()[0] in (None,SystemExit):
            input_path=pathlib.Path(sys.argv[sys.argv.index('-i')+1])
            if input_path.is_file():
                payload={'inputs':geometry_key(input_path,config),'regions':[{'translation':b.translation,'lines':b.lines.tolist(),'font_size':float(b.font_size),'dst_points':b.dst_points.tolist()} for b in rendered_blocks if getattr(b,'dst_points',None) is not None]}
                # The engine serializes rotated areas in a different coordinate frame.
                # Bind captured blocks to the input order before recording the saved geometry.
                after=regions(read_json(project(input_path)))
                rows=payload['regions']
                if len(rows)==len(before)==len(after):
                    for idx,(row,old,new) in enumerate(zip(rows,before,after)):
                        import numpy as np
                        if row['translation']!=new['translation'] or not any(
                            np.shape(row['lines'])==np.shape(item['lines']) and np.allclose(row['lines'],item['lines'],atol=0.001,rtol=0)
                            for item in (old,new)):
                            record('geometry_unmatched',idx)
                            break
                        row['lines']=new['lines']
                    else:
                        atomic_json(evidence/(input_path.stem+'-render-geometry.json'),payload)
        record('elapsed_seconds',time.perf_counter()-start)
