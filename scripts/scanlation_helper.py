"""Isolated local scanlation project operations; never reads repository configuration."""
import argparse
import base64
import copy
import hashlib
import io
import json
import math
import os
from collections import Counter, deque
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
from scanlation_runtime import cpu_default, engine_root, font_report, interpreter, readiness
REPO = engine_root()
IMAGE_EXT = {'.png','.jpg','.jpeg','.webp','.bmp','.tif','.tiff'}
FIELDS = ('center','angle','direction','alignment','font_size','font_family','fg_colors','bg_colors','line_spacing','letter_spacing','stroke_width','source_lang','target_lang','translation','translation_rich')

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def atomic_json(path, data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f:
            json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False); f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def page_body(doc):
    if isinstance(doc,dict) and 'regions' not in doc:
        candidates=[v for k,v in doc.items() if Path(k).suffix.lower() in IMAGE_EXT and isinstance(v,(dict,list))]
        if len(candidates)==1: return candidates[0]
    return doc

def regions(doc):
    doc=page_body(doc)
    if isinstance(doc,list): return doc
    if isinstance(doc,dict) and isinstance(doc.get('regions'),list): return doc['regions']
    raise ValueError('Expected regions dictionary or legacy region list')

def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def natural(path): return [int(x) if x.isdigit() else x.lower() for x in re.split(r'(\d+)',str(path))]

def images(inputs, only_pages=None):
    found=set()
    for item in inputs:
        p=Path(item).resolve()
        if not p.exists(): raise FileNotFoundError(p)
        for q in ([p] if p.is_file() else p.rglob('*')):
            if q.is_file() and q.suffix.lower() in IMAGE_EXT and 'manga_translator_work' not in q.parts and (not only_pages or q.stem in only_pages): found.add(q)
    return sorted(found,key=natural)

def project(image): return image.parent/'manga_translator_work'/'json'/f'{image.stem}_translations.json'

def valid_lines(value):
    return isinstance(value,list) and bool(value) and all(isinstance(poly,list) and len(poly)==4 and all(isinstance(pt,list) and len(pt)==2 and all(isinstance(n,(float,int)) and not isinstance(n,bool) and math.isfinite(n) for n in pt) for pt in poly) for poly in value)

def bbox(lines):
    if not valid_lines(lines): raise ValueError('lines must have shape (N,4,2), finite numeric coordinates')
    pts=[p for poly in lines for p in poly]
    return [min(p[0] for p in pts),min(p[1] for p in pts),max(p[0] for p in pts),max(p[1] for p in pts)]

def safe_config(overrides=None):
    # Allowlisted settings only: no repository config, credentials or arbitrary provider fields.
    cfg={'translator':{'translator':'none','target_lang':'CHS'},'detector':{'detector':'default'},'ocr':{'ocr':'48px'},'inpainter':{'inpainter':'lama_large','inpainting_precision':'fp32'},'colorizer':{'colorizer':'none'},'upscale':{'upscaler':'mangajanai','upscale_ratio':2},'render':{'renderer':'default','optimize_line_breaks':False,'disable_system_fonts':True},'cli':{'use_gpu':True,'format':'png','batch_concurrent':False}}
    allowed={'detector':{'detector':{'default','ctd'}},'ocr':{'ocr':{'48px','mocr'}},'inpainter':{'inpainter':{'lama_large','lama_mpe'}},'render':{'renderer':{'default'}},'colorizer':{'colorizer':{'none'}},'upscale':{'upscaler':{'realcugan','mangajanai'}}}
    for section,fields in allowed.items():
        for key,values in fields.items():
            v=(overrides or {}).get(section,{}).get(key)
            if v in values: cfg[section][key]=v
    return cfg

def prepare(work_dir,repo_root=REPO,overrides=None,psd=False,psd_script_only=False,font=None,system_fonts=False,format='png',no_gpu=None,auto_optimize_breaks=False):
    if no_gpu is None: no_gpu=cpu_default()
    result={}
    for name in ('extract_raw','render_from_json','upscale_only'):
        c=safe_config(overrides)
        c['cli'].update({k:False for k in ('template','save_text','load_text','export_from_local_json','upscale_only','colorize_only','inpaint_only','translate_only','render_only','export_editable_psd','psd_script_only')})
        c['cli'].update(use_gpu=not no_gpu,format=format)
        if name=='extract_raw': c['cli'].update(template=True,save_text=True)
        elif name=='render_from_json': c['cli'].update(load_text=True,save_text=True,overwrite=True,export_editable_psd=bool(psd or psd_script_only),psd_script_only=bool(psd_script_only))
        else: c['cli']['upscale_only']=True
        if name!='upscale_only': c['upscale']['upscale_ratio']=None
        c['render'].update(disable_system_fonts=not system_fonts,optimize_line_breaks=auto_optimize_breaks)
        if font: c['render']['font_path']=font
        atomic_json(Path(work_dir)/(name+'.json'),c); result[name]=c
    return result

def pack(inputs,only_pages=None,only_missing_output=None,series_glossary=None,require_psd=False,*,qc_reports=None):
    out={'schema':'scanlation.review.v1','glossary':read_json(series_glossary) if series_glossary and Path(series_glossary).exists() else {},'pages':[]}
    for image in images(inputs,only_pages):
        if only_missing_output:
            from page_evidence import next_stage
            if next_stage(only_missing_output, image, require_psd) == "complete":
                continue
        path=project(image)
        if not path.exists(): raise FileNotFoundError(path)
        data=path.read_bytes()
        doc=json.loads(data.decode('utf-8-sig'))
        page={'page':image.stem,'image':str(image),'project':str(path),
              'source_sha256':hashlib.sha256(data).hexdigest(),'regions':[]}
        if qc_reports is not None:
            qc_reports[str(image)]=validate(doc)
        for i,r in enumerate(regions(doc)):
            entry={k:copy.deepcopy(r[k]) for k in FIELDS if k in r}
            entry.update(region_id=i,bbox=bbox(r.get('lines')),text=r.get('text',''.join(r.get('texts',[]))))
            page['regions'].append(entry)
        out['pages'].append(page)
    return out

def rich_valid(value, _style_only=False):
    # Conservative portable subset, fail closed on unsupported features.
    if isinstance(value,dict) and value.get('format')=='richtext.v1':
        if set(value)-{'format','blocks'} or not isinstance(value.get('blocks'),list) or not value['blocks']: return False
        def inline_valid(node):
            if not isinstance(node,dict): return False
            if node.get('type')=='text':
                if set(node)-{'type','text','style'} or not isinstance(node.get('text'),str): return False
                surrogate={'schema':'richtext.v1','paragraphs':[{'runs':[{'text':node['text'],'style':node.get('style',{})}]}]}
                return rich_valid(surrogate, _style_only=True)
            if node.get('type')=='tcy':
                return not (set(node)-{'type','content'}) and isinstance(node.get('content'),list) and bool(node['content']) and all(inline_valid(n) for n in node['content'])
            return False
        return all(isinstance(b,dict) and not(set(b)-{'type','inlines'}) and b.get('type')=='paragraph' and isinstance(b.get('inlines'),list) and bool(b['inlines']) and all(inline_valid(n) for n in b['inlines']) for b in value['blocks'])
    if not _style_only: return False
    if not isinstance(value,dict) or value.get('schema')!='richtext.v1' or set(value)-{'schema','paragraphs'}: return False
    paras=value.get('paragraphs')
    if not isinstance(paras,list) or not paras: return False
    for p in paras:
        if not isinstance(p,dict) or set(p)-{'runs','alignment','direction'} or not isinstance(p.get('runs'),list) or not p['runs']: return False
        for r in p['runs']:
            if not isinstance(r,dict) or set(r)-{'text','style','type'} or not isinstance(r.get('text'),str): return False
            style=r.get('style',{})
            if not isinstance(style,dict) or set(style)-{'fontFamily','fontSize','color','bold','italic','tcy','transform','stroke','outerStroke'}: return False
            if 'transform' in style:
                t=style['transform']
                if not isinstance(t,dict) or set(t)-{'offsetX','offsetY','rotation'} or not all(isinstance(v,(float,int)) and math.isfinite(v) for v in t.values()): return False
            for key in ('stroke','outerStroke'):
                if key in style:
                    s=style[key]
                    if not isinstance(s,dict) or set(s)-{'color','width','enabled'}: return False
                    if 'width' in s and (not isinstance(s['width'],(int,float)) or not math.isfinite(s['width']) or s['width']<0): return False
    return True

def invalid_break(text):
    return (re.search(r'\r|\n|\\[nr]|<br\s*/?>|【BR】', text, re.I)
            or text.startswith('[BR]') or text.endswith('[BR]')
            or re.search(r'\[BR\]\s*\[BR\]', text))


def validate(doc):
    doc=page_body(doc)
    errors=[]; warnings=[]
    alignment_hints = []
    ellipsis_line_hints = []
    try: rr=regions(doc)
    except ValueError as e: return {'errors':[str(e)],'warnings':[]}
    for i,r in enumerate(rr):
        label=f'region {i}: '
        if not isinstance(r,dict): errors.append(label+'not object'); continue
        if not isinstance(r.get('texts'),list) or not r['texts'] or not all(isinstance(s,str) and bool(s) for s in r['texts']): errors.append(label+'texts must be nonempty strings')
        if not valid_lines(r.get('lines')): errors.append(label+'invalid lines')
        t=r.get('translation','')
        if not isinstance(t,str): errors.append(label+'translation not string'); continue
        source=r.get('texts',[])
        if isinstance(source,list) and any(isinstance(s,str) and s.strip() for s in source) and not t.strip(): errors.append(label+'empty translation')
        if invalid_break(t): errors.append(label+'invalid break')
        elif r.get('direction') == 'v' and r.get('alignment') != 'left' and '[BR]' in t:
            columns = [part for part in t.split('[BR]') if part.strip()]
            if len(columns) >= 2 and any(c.isalnum() for part in columns for c in part):
                alignment_hints.append(dict(region_id=i, alignment=r.get('alignment'), columns=len(columns)))
        elif r.get('direction') == 'h' and '[BR]' in t and any(c in t for c in '….．'):
            lines = t.split('[BR]')
            if all(line.strip() for line in lines):
                dots = [j for j, line in enumerate(lines)
                        if re.fullmatch(r'(?:…+|[.．]{3,})', ''.join(line.split()))]
                if dots:
                    ellipsis_line_hints.append(dict(region_id=i, line_ids=dots, line_count=len(lines)))
        if 'translation_rich' in r and not rich_valid(r['translation_rich']): errors.append(label+'unsupported richtext.v1')
        if re.search('[\u3040-\u30ff]',t): warnings.append(label+'Japanese kana remain')
        if re.search(r'[，︐、︑]', t):
            warnings.append(label + 'review comma or enumeration comma. Use [BR] or a space for dialogue pauses. '
                            'Keep punctuation needed for lists, long narration or letters.')
        if re.search(r'[。︒]\s*(?:\[BR\]|$)', t):
            warnings.append(label + 'omit periods before [BR] and final periods in short text')
        for a,b in [('(',')'),('（','）'),('「','」'),('『','』'),('“','”'),('‘','’'),('[',']')]:
            if t.count(a)!=t.count(b): warnings.append(label+'unbalanced '+a+b)
        if t.count('"')%2: warnings.append(label+'unbalanced quote')
    if rr and not (doc.get('mask_raw') if isinstance(doc,dict) else any(r.get('mask_raw') for r in rr)): warnings.append('regions exist without mask_raw')
    report = {'errors':errors,'warnings':warnings}
    if alignment_hints:
        report['alignment_hints'] = alignment_hints
    if ellipsis_line_hints:
        report['ellipsis_line_hints'] = ellipsis_line_hints
    return report

def normalized(t): return re.sub(r'\r\n|\r|\n|\\r\\n|\\[nr]|<br\s*/?>|【BR】','[BR]',t,flags=re.I)

def new_region(item,base=None):
    r=copy.deepcopy(base or {})
    r.pop('translation_rich',None)
    for k in FIELDS:
        if k in item: r[k]=copy.deepcopy(item[k])
    # Keep added lettering legible when the caller supplies geometry and text only.
    # The engine's default same-color heavy stroke can fill in small glyphs.
    if base is None:
        r.setdefault('fg_colors',[0,0,0])
        r.setdefault('bg_colors',[255,255,255])
        r.setdefault('stroke_width',0.035)
    if 'lines' in item: r['lines']=copy.deepcopy(item['lines'])
    elif 'bbox' in item:
        x0,y0,x1,y1=item['bbox']
        if x1<=x0 or y1<=y0: raise ValueError('bbox must have positive extent')
        r['lines']=[[[x0,y0],[x1,y0],[x1,y1],[x0,y1]]]
    else: raise ValueError('new region requires explicit lines or bbox')
    box=bbox(r['lines']); r['center']=[(box[0]+box[2])/2,(box[1]+box[3])/2]
    r['texts']=item.get('texts') or [item.get('text') or ' ']
    r['translation']=normalized(r.get('translation','')); r['translation_raw']=r['translation']
    return r

def refinement_patches(refinements, size, source_regions, kept_regions):
    from PIL import Image, ImageDraw

    def overlaps(a, b):
        return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])

    if not isinstance(refinements, list):
        raise ValueError('mask_refinements must be a list')
    width, height = size
    # Protected quadrilaterals include their rightmost and bottommost pixels.
    region_boxes = [
        [(math.floor(x0), math.floor(y0), math.floor(x1) + 1, math.floor(y1) + 1)
         for x0, y0, x1, y1 in (bbox([line]) for line in region['lines'])]
        for region in source_regions
    ]
    patches = []
    for index, refinement in enumerate(refinements):
        label = f'mask_refinements[{index}]'
        if not isinstance(refinement, dict):
            raise ValueError(f'{label} must contain bbox and polygons')
        box = refinement.get('bbox')
        if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box):
            raise ValueError(f'{label} bbox must contain four integer coordinates')
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError(f'{label} bbox outside the original image or empty')
        polygons = refinement.get('polygons')
        if not isinstance(polygons, list):
            raise ValueError(f'{label} requires a list of polygons')
        touching = {i for i, boxes in enumerate(region_boxes) if any(overlaps(box, other) for other in boxes)}
        if polygons and touching & kept_regions:
            raise ValueError(f'{label} overlaps a keep_original region')
        if not polygons and touching - kept_regions:
            raise ValueError(f'{label} empty polygons may only touch keep_original regions')
        targets = refinement.get('region_ids')
        if targets is not None:
            if not isinstance(targets, list) or any(type(i) is not int or i not in touching for i in targets):
                raise ValueError(f'{label} region_ids must refer to source regions inside its bbox')
            if touching - set(targets):
                raise ValueError(f'{label} overlaps an unselected neighboring region')
        elif len(touching) > 1:
            raise ValueError(f'{label} overlaps multiple regions; use region_ids to identify the intended regions')
        if any(overlaps(box, other) for other, _ in patches):
            raise ValueError(f'{label} overlaps another refinement')
        patch = Image.new('L', (x1 - x0, y1 - y0))
        draw = ImageDraw.Draw(patch)
        for polygon in polygons:
            if not isinstance(polygon, list) or len(polygon) < 3 or not all(
                isinstance(point, list) and len(point) == 2 and all(type(n) is int for n in point)
                and x0 <= point[0] < x1 and y0 <= point[1] < y1 for point in polygon
            ):
                raise ValueError(f'{label} polygon vertices must be integer pixels inside its bbox')
            twice_area = sum(x * y_next - x_next * y
                             for (x, y), (x_next, y_next) in zip(polygon, polygon[1:] + polygon[:1]))
            if not twice_area:
                raise ValueError(f'{label} polygon has zero area')
            draw.polygon([(x - x0, y - y0) for x, y in polygon], fill=255)
        patches.append((box, patch))
    return patches


def shared_mask(doc):
    rows = regions(doc)
    if isinstance(doc, dict):
        value = doc.get('mask_raw')
    else:
        if any(not isinstance(row, dict) for row in rows):
            raise ValueError('legacy mask preview requires region objects')
        values = {row['mask_raw'] for row in rows if row.get('mask_raw')}
        if len(values) > 1:
            raise ValueError('legacy project has ambiguous masks')
        value = next(iter(values), None)
    if not isinstance(value, str) or not value:
        raise ValueError('mask preview requires mask_raw')
    return value


def decode_mask(raw):
    from PIL import Image
    prefix = ''
    if raw.startswith('data:'):
        prefix, raw = raw.split(',', 1)
        prefix += ','
    with Image.open(io.BytesIO(base64.b64decode(raw, validate=True))) as encoded:
        return prefix, encoded.convert('L')


def union_box(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def connected_leaks(outside, contacts):
    """Label only seeded 8-connected components, once even when two boxes share one."""
    from PIL import Image, ImageDraw, ImageOps
    bits = bytearray(ImageOps.expand(outside.point([0] + [1] * 255), border=1).tobytes())
    stride = outside.width + 2
    runs = re.compile(b'\x01+')
    labels = Image.new('I', outside.size)
    draw = ImageDraw.Draw(labels)
    bounds = {}

    def label_component(seed, label):
        stack = [seed]
        left, top, right, bottom = outside.width, outside.height, 0, 0
        while stack:
            pos = stack.pop()
            if not bits[pos]:
                continue
            start = bits.rfind(b'\0', 0, pos) + 1
            end = bits.find(b'\0', pos)
            bits[start:end] = bytes(end - start)
            row, col = divmod(start, stride)
            y, x0, x1 = row - 1, col - 1, col - 1 + end - start
            draw.line((x0, y, x1 - 1, y), fill=label)
            left, top = min(left, x0), min(top, y)
            right, bottom = max(right, x1), max(bottom, y + 1)
            for shift in (-stride, stride):
                # One extra pixel at each end includes both diagonals.
                stack.extend(run.start() for run in runs.finditer(bits, start + shift - 1, end + shift + 1))
        return [left, top, right, bottom]

    def boundary(width, height):
        for x in range(width):
            yield x, 0
            if height > 1:
                yield x, height - 1
        for y in range(1, height - 1):
            yield 0, y
            if width > 1:
                yield width - 1, y

    records = []
    for box, touching in contacts:
        component_ids = set()
        for dx, dy in boundary(*touching.size):
            if not touching.getpixel((dx, dy)):
                continue
            x, y = box[0] + dx, box[1] + dy
            for ny in range(max(0, y - 1), min(y + 2, outside.height)):
                for nx in range(max(0, x - 1), min(x + 2, outside.width)):
                    pos = (ny + 1) * stride + nx + 1
                    if bits[pos]:
                        label = len(bounds) + 1
                        bounds[label] = label_component(pos, label)
                    else:
                        label = labels.getpixel((nx, ny))
                    if label:
                        component_ids.add(label)
        leaked = union_box([bounds[label] for label in component_ids])
        records.append(dict(bbox=box, leaked_bbox=leaked,
                            suggested_enlarged_bbox=union_box([box, leaked])))
    return records, labels.convert('L').point([0] + [255] * 255)


def mask_edit(doc,operations,patches=(),image_size=None,restores=(), *, diagnostics=None):
    from PIL import ImageChops, ImageDraw, ImageFilter
    if not operations and not patches and not restores: return []
    if not isinstance(doc,dict) or not doc.get('mask_raw'): raise ValueError('mask edits require dictionary project with mask_raw')
    prefix, m = decode_mask(doc['mask_raw'])
    draw = ImageDraw.Draw(m)
    original_mask = m.copy() if patches else None
    warnings = []
    for (x0,y0,_,_), patch in restores:
        m.paste(patch,(x0,y0))
    for lines,fill in operations:
        for poly in lines: draw.polygon([tuple(p) for p in poly],fill=fill)
    if patches:
        if m.size != image_size:
            raise ValueError('mask_refinements require a mask at the original image size')
        # Only original pixels still left after all replacements can leave a rim.
        outside = ImageChops.darker(original_mask, m)
        for box, _ in patches:
            outside.paste(0, tuple(box))
        contacts = []
        for box, patch in patches:
            x0, y0, x1, y1 = box
            neighbors = outside.crop((x0 - 1, y0 - 1, x1 + 1, y1 + 1)).filter(ImageFilter.MaxFilter(3))
            touching = neighbors.crop((1, 1, x1 - x0 + 1, y1 - y0 + 1))
            crossing = ImageChops.darker(original_mask.crop(box), touching)
            if crossing.getbbox():
                if diagnostics is not None:
                    contacts.append((box, crossing))
                warnings.append(f"mask_refinements bbox {box} leaves connected old mask outside the box. "
                                "Check mask_raw and enlarge the bbox.")
            m.paste(patch, (x0, y0))
        if contacts:
            diagnostics['leaked_mask_boxes'], diagnostics['highlight'] = connected_leaks(outside, contacts)
    buf=io.BytesIO(); m.save(buf,format='PNG'); doc['mask_raw']=prefix+base64.b64encode(buf.getvalue()).decode()
    return warnings


def applied_marker(image):
    return project(image).parent.parent / 'qc' / (image.stem + '.json')


def restore_ocr_sizes(page_name, baseline, output, retained, excluded):
    originals = {}
    for region in baseline['regions']:
        originals.setdefault(tuple(region['bbox']), []).append(region.get('font_size'))
    counts = Counter(tuple(bbox(r['lines'])) for r in output)
    resets = []
    for index, region in retained:
        box = tuple(bbox(region['lines']))
        sizes = originals.get(box, ())
        if box in excluded or counts[box] != 1 or len(sizes) != 1:
            continue
        size = sizes[0]
        if type(size) in (int, float) and math.isfinite(size) and size > 0 and region.get('font_size') != size:
            resets.append({'page': page_name, 'region_id': index, 'from': region.get('font_size'), 'to': size})
            region['font_size'] = size
    return resets


def prepare_review(review, only_pages=None, keep_font_size=False, keep_rich_text=False, raw_breaks=False,
                   fit_dialogue=False, record_edits=False, ocr_baseline=None, applied=(), *, diagnostics=None):
    if fit_dialogue and keep_font_size: raise ValueError("Choose automatic fitting or page size lock")
    if applied and ocr_baseline is None:
        raise ValueError('--applied requires --ocr-baseline')
    baselines = load_ocr_pages(ocr_baseline) if ocr_baseline is not None else None
    history = load_applied_history(applied)
    pending=[]
    unresolved = []
    evidence = {}
    markers = {}
    resets = []
    apply_id = uuid.uuid4().hex if record_edits else None
    ellipsis_cleanup=[]
    mask_refinement_warnings=[]
    for page in review['pages']:
        if only_pages and page['page'] not in only_pages: continue
        path=Path(page['project']); image=Path(page['image'])
        if path.resolve()!=project(image).resolve(): raise ValueError('project path does not match image')
        project_data = path.read_bytes()
        if hashlib.sha256(project_data).hexdigest() != page.get('source_sha256'):
            raise ValueError('stale review pack; repack before editing')
        key = image.stem.casefold()
        baseline = None
        excluded = set()
        marker_path = applied_marker(image)
        marker = {}
        source_hash = digest(image) if baselines is not None or record_edits else None
        if baselines is not None:
            if key not in baselines or page['page'].casefold() != key:
                raise ValueError(f'Missing or mismatched OCR baseline page: {image.stem}')
            baseline = baselines[key]
            if baseline['source_image_sha256'] != source_hash:
                raise ValueError(f'Source image differs from OCR baseline: {image.stem}')
        at_origin = baseline is not None and page['source_sha256'] == baseline['source_sha256']
        if (record_edits or baselines is not None) and not at_origin and marker_path.is_file():
            marker = read_json(marker_path)
            if not isinstance(marker, dict) or 'apply_id' not in marker:
                raise ValueError(f'Invalid apply marker: {image.stem}')
            if baselines is not None and (not isinstance(marker['apply_id'], str) or not marker['apply_id']):
                raise ValueError(f'Missing apply ID: {image.stem}')
        if baselines is not None and not at_origin:
            excluded = verified_exclusions(image, baseline, page['source_sha256'], marker, history)
        outer = json.loads(project_data.decode('utf-8-sig'))
        doc = page_body(outer)
        wrapper_key=next((k for k,v in outer.items() if v is doc),None) if doc is not outer else None
        page_diagnostics = None
        if diagnostics is not None:
            shared_mask(doc)
            page_diagnostics = diagnostics[image] = {'leaked_mask_boxes': []}
        rr=regions(doc); original=copy.deepcopy(rr); edits={}
        for e in page['regions']:
            idx=e['region_id']
            if not isinstance(idx,int) or idx<0 or idx>=len(rr) or idx in edits: raise ValueError('invalid/duplicate region_id')
            edits[idx]=e
        masks=[]; removed=set(); split={}; changed=False; locked=keep_font_size
        for i,e in edits.items():
            r=rr[i]
            if 'text' in e and e['text']!=r.get('text',''.join(r.get('texts',[]))):
                if not isinstance(e['text'],str) or not e['text']: raise ValueError('corrected OCR text must be nonempty')
                r['texts']=[e['text']]
                if 'text' in r: r['text']=e['text']
            if e.get('action')=='keep_original' or e.get('keep_original'):
                masks.append((r['lines'],0)); removed.add(i); continue
            if e.get('action') not in (None,''): raise ValueError('unknown action')
            if 'split' in e:
                if not e['split']: raise ValueError('split cannot be empty')
                split[i]=[new_region(s,r) for s in e['split']]; changed=True
                if any('font_size' in s for s in e['split']): locked=True
                continue
            t=e.get('translation',r.get('translation',''))
            if not raw_breaks: t=normalized(t)
            if t!=r.get('translation',''):
                changed=True; r['translation']=t; r['translation_raw']=t
                if not keep_rich_text: r.pop('translation_rich',None)
            for k in FIELDS:
                if k not in e or k=='translation': continue
                if k=='translation_rich':
                    if not rich_valid(e[k]): raise ValueError('invalid richtext.v1')
                    # Unchanged old rich text must not silently override changed plain text.
                    if t!=original[i].get('translation','') and not keep_rich_text and e[k]==original[i].get(k): continue
                if k=='font_size' and e[k]!=r.get(k): locked=True
                r[k]=copy.deepcopy(e[k])
        kept_regions = set(removed)
        for i,e in edits.items():
            if 'merge_into' not in e: continue
            j=e['merge_into']
            if not isinstance(j,int) or j==i or j<0 or j>=len(rr) or j in removed or i in removed or j in split or i in split or 'merge_into' in edits.get(j,{}): raise ValueError('invalid/ambiguous merge target')
            rr[j]['lines']+=copy.deepcopy(rr[i]['lines']); rr[j]['texts']+=rr[i]['texts']; rr[j]['translation']='[BR]'.join(filter(None,[rr[j].get('translation',''),rr[i].get('translation','')])); rr[j]['translation_raw']=rr[j]['translation']; rr[j].pop('translation_rich',None)
            box=bbox(rr[j]['lines']); rr[j]['center']=[(box[0]+box[2])/2,(box[1]+box[3])/2]; removed.add(i); changed=True
        output=[]
        for i,r in enumerate(rr):
            if i not in removed: output.extend(split.get(i,[r]))
        for a in page.get('add_regions',[]):
            if not isinstance(a.get('erase_background'),bool): raise ValueError('add_regions requires explicit erase_background boolean')
            r=new_region(a); output.append(r); changed=True
            if 'font_size' in a: locked=True
            if a['erase_background']: masks.append((r['lines'],255))
        for polygon in page.get('erase_polygons', []):
            if not valid_lines([polygon]):
                raise ValueError("Invalid cleanup quadrilateral")
            masks.append(([polygon],255))
        requested = [i for i,e in edits.items() if e.get('clean_trailing_ellipsis') is True]
        journal_root = path.parent.parent/'ellipsis'/image.name
        restores,proofs = [],[]
        if requested or (kept_regions and journal_root.is_dir()):
            from trailing_ellipsis import mask_additions,restore_kept
            mask_values = ([doc.get('mask_raw')] if isinstance(doc,dict) else
                           [r['mask_raw'] for r in original if r.get('mask_raw')])
            shared = mask_values[0] if mask_values and len(set(mask_values)) == 1 else None
            source_hash = source_hash or digest(image)
            journal = journal_root/source_hash[:16]
            restores = restore_kept(shared, kept_regions, original, journal, source_hash)
            marked = []
            for i in requested:
                text = rr[i].get('translation','')
                if (i not in removed and i not in split and original[i].get('direction') == 'v'
                        and rr[i].get('direction') == 'v' and isinstance(text,str)
                        and any(ch.isalnum() for ch in text) and text.rstrip().endswith(('…','︙','⋯','...'))):
                    marked.append((i, original[i].get('font_size')))
                else:
                    ellipsis_cleanup.append({'page': image.stem, 'region_id': i, 'status':'review', 'boxes':[]})
            if marked:
                protected = [m['bbox'] for m in page.get('mask_refinements', []) if isinstance(m,dict) and 'bbox' in m]
                checks,proofs = mask_additions(image,shared,marked,[bbox(r['lines']) for r in original],protected,original,journal,source_hash)
                ellipsis_cleanup.extend(checks)
                for check in checks:
                    if check.get('strip'):
                        l,t,r,b = check['strip']
                        masks.append(([[[l,t],[r-1,t],[r-1,b-1],[l,b-1]]],255))
        patches = []
        page_mask_warnings = []
        image_size = None
        if 'mask_refinements' in page and page['mask_refinements'] != []:
            from PIL import Image
            with Image.open(image) as source_image:
                image_size = source_image.size
            patches = refinement_patches(page['mask_refinements'], image_size, original, kept_regions)
        boxes = set()
        if record_edits or baseline is not None:
            boxes = added_boxes(page)
            boxes.update(tuple(bbox(rr[e['merge_into']]['lines'])) for e in edits.values() if 'merge_into' in e)
        legacy_locked = (baseline is not None and isinstance(doc, list)
                         and (locked or any(r.get('skip_font_scaling') for r in original)))
        keep_legacy_flags = legacy_locked and not changed and not locked
        if fit_dialogue: locked=False; changed=True
        if baseline is not None:
            effective_locked = legacy_locked or locked or (
                isinstance(doc, dict) and not changed and doc.get('skip_font_scaling'))
            if not effective_locked:
                retained = ((i, r) for i, r in enumerate(rr)
                            if i not in removed and i not in split
                            and r.get('font_size') == original[i].get('font_size'))
                resets.extend(restore_ocr_sizes(image.stem, baseline, output, retained, excluded | boxes))
        if isinstance(doc,dict):
            doc['regions']=output
            if changed: doc['skip_text_replacements']=False; doc['skip_font_scaling']=bool(locked)
            elif locked: doc['skip_font_scaling']=True
        else:
            doc=output
            if masks or patches:
                owners=[r for r in original if r.get('mask_raw')]
                if not owners or not output: raise ValueError('legacy mask edit cannot preserve metadata without an output region')
                if len({r['mask_raw'] for r in owners})!=1: raise ValueError('legacy project has ambiguous masks')
                holder={'mask_raw':owners[0]['mask_raw']}
                page_mask_warnings = mask_edit(holder,masks,patches,image_size,restores,diagnostics=page_diagnostics)
                for r in output:
                    if 'mask_raw' in r: r['mask_raw']=holder['mask_raw']
                if not any('mask_raw' in r for r in output): output[0]['mask_raw']=holder['mask_raw']
                for r in output:
                    r['skip_text_replacements'] = False
                    if not keep_legacy_flags:
                        r['skip_font_scaling'] = bool(locked)
        if isinstance(doc,dict):
            page_mask_warnings = mask_edit(doc,masks,patches,image_size,restores,diagnostics=page_diagnostics)
        warnings = [f"page {image.stem} {warning}" for warning in page_mask_warnings]
        mask_refinement_warnings.extend(warnings)
        if page_diagnostics is not None:
            page_diagnostics['mask_refinement_warnings'] = warnings
        # Structural errors always block mutation; untranslated untouched regions may be reviewed later.
        report=validate(doc)
        if page_diagnostics is not None:
            for field in ('alignment_hints', 'ellipsis_line_hints'):
                if field in report:
                    page_diagnostics[field] = report[field]
        structural=[e for e in report['errors'] if 'empty translation' not in e and 'invalid break' not in e]
        if structural: raise ValueError('; '.join(structural))
        prior = marker
        if not at_origin and not prior and marker_path.is_file():
            # Legacy mask previews and plain edits can have opaque sidecars.
            # Never use those as evidence or relax the verified history path.
            raw_marker = marker_path.read_bytes()
            if b'column_reviews' in raw_marker or b'column_binding' in raw_marker:
                prior = json.loads(raw_marker.decode('utf-8-sig'))
        previous = prior.get('column_reviews', [])
        if previous and (prior.get('column_binding') != column_binding(prior)
                         or prior.get('source_image_sha256') != (source_hash or digest(image))):
            raise ValueError(f'{image.stem}: stale column decision')
        decisions, missing, new_hits = review_columns(
            original, edits, rr, split, output, page.get('add_regions', []), previous)
        if page_diagnostics is not None:
            if new_hits:
                page_diagnostics['pending_output_columns'] = new_hits
            if missing:
                page_diagnostics['pending_columns'] = missing
        else:
            unresolved.extend(column_errors(image, missing))
            unresolved.extend(column_errors(image, new_hits, 'output region'))
            if not record_edits and (decisions or previous):
                raise ValueError('A column decision requires --record-edits')
        if wrapper_key is not None: outer[wrapper_key]=doc
        if record_edits:
            if page['page'] != image.stem or image.stem.casefold() in evidence:
                raise ValueError(f"Invalid or duplicate applied page: {image.stem}")
            # Keep the receipt local to this edit. Only the marker carries cumulative exclusions.
            origin = None
            if baseline is not None:
                origin = baseline['source_sha256']
            elif not marker:
                origin = page['source_sha256']
            elif (marker.get('after_sha256') == page['source_sha256']
                  and marker.get('source_image_sha256') == source_hash and 'excluded_boxes' in marker):
                try:
                    excluded = checked_boxes(marker['excluded_boxes'])
                    origin = marker.get('ocr_project_sha256')
                except ValueError:
                    # Plain apply can still issue its per-edit receipt without vouching for history.
                    pass
            markers[key] = {'apply_id': apply_id}
            if origin is not None:
                markers[key].update(ocr_project_sha256=origin, source_image_sha256=source_hash,
                                    excluded_boxes=sorted(excluded | boxes))
            evidence[key] = {
                'parent_apply_id': marker.get('apply_id'),
                'page': image.stem, 'source_image_sha256': source_hash,
                'before_sha256': page['source_sha256'], 'excluded_boxes': sorted(boxes), 'apply_id': apply_id,
            }
            if decisions:
                evidence[key]['column_reviews'] = decisions
                markers[key]['column_reviews'] = decisions
                markers[key]['source_image_sha256'] = source_hash
        pending.append((path,outer if wrapper_key is not None else doc,bool(masks or patches),image,proofs))
    if unresolved:
        raise ValueError('; '.join(unresolved))
    if record_edits and only_pages and set(only_pages) != {row['page'] for row in evidence.values()}:
        raise ValueError('Requested pages missing from the edit pack')
    result = {'updated':[str(p[0]) for p in pending]}
    if record_edits:
        result.update(schema='scanlation.applied.v1', pages=list(evidence.values()))
    if resets:
        result['ocr_font_size_resets'] = resets
    if ellipsis_cleanup:
        result['ellipsis_cleanup'] = ellipsis_cleanup
    if mask_refinement_warnings:
        result['mask_refinement_warnings'] = mask_refinement_warnings
    return pending, evidence, markers, result


def apply(review, only_pages=None, keep_font_size=False, keep_rich_text=False, raw_breaks=False,
          no_backup=False, series_glossary=None, fit_dialogue=False, record_edits=False,
          ocr_baseline=None, applied=()):
    pending, evidence, markers, result = prepare_review(
        review, only_pages, keep_font_size, keep_rich_text, raw_breaks, fit_dialogue, record_edits,
        ocr_baseline, applied)
    for path,doc,invalidate,image,proofs in pending:
        if not no_backup:
            backup=Path(str(path)+'.bak')
            if backup.exists(): backup=Path(str(path)+'.'+digest(path)[:12]+'.bak')
            if not backup.exists(): shutil.copy2(path,backup)
        # Invalidate first: failure cannot leave a stale cache next to a changed mask.
        if invalidate:
            folder=path.parent.parent/'inpainted'
            if folder.exists():
                for p in folder.iterdir():
                    if p.is_file() and p.stem==image.stem+'_inpainted' and p.suffix.lower() in IMAGE_EXT: p.unlink()
        source=path.parent.parent/'originals'/f'{image.stem}_original.json'
        if source.exists():
            backup=Path(str(source)+'.source.bak')
            if backup.exists(): backup=Path(str(source)+'.'+digest(source)[:12]+'.source.bak')
            if backup.exists():
                if backup.read_bytes()!=source.read_bytes(): raise ValueError('original-map backup collision')
                source.unlink()
            else: source.rename(backup)
        for proof_path,proof in proofs:
            if not proof_path.exists():
                atomic_json(proof_path,proof)
        atomic_json(path,doc)
        if record_edits:
            step = evidence[image.stem.casefold()]
            step['after_sha256'] = digest(path)
            marker = markers[image.stem.casefold()]
            marker['after_sha256'] = step['after_sha256']
            if marker.get('column_reviews'):
                marker['column_binding'] = column_binding(marker)
            atomic_json(applied_marker(image), marker)
    if series_glossary:
        g=read_json(series_glossary) if Path(series_glossary).exists() else {}; g.update(review.get('glossary',{})); atomic_json(series_glossary,g)
    return result

def added_boxes(review):
    added = list(review.get("add_regions", ()))
    for edit in review["regions"]:
        if edit.get("action") != "keep_original" and not edit.get("keep_original"):
            added.extend(edit.get("split", ()))
    return {tuple(bbox(item["lines"]) if "lines" in item else item["bbox"]) for item in added}


def font_size_warnings(original_regions, current_regions, replaced=()):
    original_boxes = Counter(tuple(region["bbox"]) for region in original_regions)
    current_boxes = Counter(tuple(region["bbox"]) for region in current_regions)
    original_sizes = {
        tuple(region["bbox"]): region.get("font_size")
        for region in original_regions
        if original_boxes[tuple(region["bbox"])] == 1
    }
    for region in current_regions:
        box = tuple(region["bbox"])
        if current_boxes[box] != 1 or box in replaced:
            continue
        original_size = original_sizes.get(box)
        size = region.get("font_size")
        if type(original_size) in (int, float) and type(size) in (int, float) and 0 < size < original_size * 0.85:
            yield f"region {region['region_id']}: font_size {size:g} is below 85% of OCR font_size {original_size:g}"


def chapter_pages(pages):
    indexed = {}
    for page in pages:
        key = page['page'].casefold()
        if key in indexed:
            raise ValueError(f"Duplicate page stem: {key}")
        indexed[key] = page
    return indexed


def chapter_images(inputs, only_pages):
    discovered = images(inputs)
    indexed = chapter_pages({'page': image.stem, 'image': image} for image in discovered)
    selected = {name.casefold() for name in only_pages} if only_pages else set(indexed)
    missing = selected - indexed.keys()
    if missing or not selected:
        raise ValueError(f"Missing input pages: {sorted(missing) or list(inputs)}")
    return [row['image'] for key, row in indexed.items() if key in selected]


def preview_paths(images_by_page, selected, inputs, out, review):
    destination = Path(out)
    png_file = destination.suffix.casefold() == '.png'
    if len(selected) > 1 and (png_file or destination.is_file()
                              or (destination.suffix and not destination.is_dir())):
        raise ValueError('Multiple mask previews require an output directory')

    sources = [Path(row['image']) for row in images_by_page.values()]
    roots = set()
    for item in map(Path, inputs or ()):
        roots.add(item.resolve() if item.is_dir() else item.parent.resolve())
    for source in sources:
        roots.update((source.parent.resolve(), source.resolve().parent))
    protected_files = [*sources, *([Path(review)] if review else [])]
    # samefile identities cover hard links and alternate Windows volume spellings.
    def identity(path):
        stat = path.stat()
        return stat.st_dev, stat.st_ino
    root_ids = {identity(root) for root in roots if root.is_dir()}
    source_ids = {identity(path) for path in protected_files if path.is_file()}
    outputs = {}
    seen = set()
    for row in selected:
        source = Path(row['image'])
        name = destination if png_file else destination / (source.stem + '-mask-preview.png')
        target = name.resolve()
        if (any(target.is_relative_to(root) for root in roots)
                or any(p.is_dir() and identity(p) in root_ids for p in target.parents)
                or (target.is_file() and identity(target) in source_ids)):
            raise ValueError(f'Preview output must be outside the input trees: {name}')
        if target in seen or target.is_dir():
            raise ValueError(f'Invalid or duplicate preview output: {name}')
        seen.add(target)
        outputs[source] = target
    return outputs


def preview_grid(view, box, step):
    from PIL import ImageDraw
    draw = ImageDraw.Draw(view, 'RGBA')
    x0, y0, x1, y1 = box
    grid_color = (40, 69, 100, 46)
    ink = (18, 42, 69, 210)
    halo = (255, 255, 255, 210)
    # Keep coordinates legible even when the grid itself is dense.
    label_step = step * max(1, math.ceil(38 / step))
    def tick(x, y, coordinate):
        label = str(coordinate)
        left, top, right, bottom = draw.textbbox((0, 0), label, stroke_width=1)
        if right - left <= view.width and y + bottom <= view.height:
            x = max(-left, min(x, view.width - right))
            draw.text((x, y), label, fill=ink, stroke_width=1, stroke_fill=halo)

    for x in range(x0 + (-x0 % step), x1, step):
        draw.line((x - x0, 0, x - x0, view.height - 1), fill=grid_color)
        if x % label_step == 0:
            tick(x - x0 + 2, 1, x)
    for y in range(y0 + (-y0 % step), y1, step):
        draw.line((0, y - y0, view.width - 1, y - y0), fill=grid_color)
        if y % label_step == 0 and y - y0 >= 13:
            tick(2, y - y0 + 2, y)
    # A crop between two ticks still has an absolute origin.
    draw.text((2, view.height - 2), f'({x0}, {y0})', anchor='ls', fill=ink,
              stroke_width=1, stroke_fill=halo)


def draw_mask_preview(image, doc, boxes, diagnostic, crop, grid):
    from PIL import Image, ImageDraw
    _, mask = decode_mask(shared_mask(page_body(doc)))
    with Image.open(image) as source:
        if source.size != mask.size:
            raise ValueError(f'mask_raw size differs from working image: {image}')
        box = crop or (0, 0, *source.size)
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= source.width and 0 <= y0 < y1 <= source.height):
            raise ValueError('--bbox must be a nonempty half-open rectangle inside the working image')
        view = source.crop(box).convert('RGB')
    view.paste((255, 30, 42), mask=mask.crop(box).point(lambda v: (v * 116 + 127) // 255))
    if grid:
        preview_grid(view, box, grid)
    draw = ImageDraw.Draw(view)
    for left, top, right, bottom in boxes:
        draw.rectangle((left - x0, top - y0, right - x0 - 1, bottom - y0 - 1), outline=(0, 209, 230))
    if 'highlight' in diagnostic:
        view.paste((50, 255, 0), mask=diagnostic['highlight'].crop(box))
    return view, list(box)


def mask_preview(inputs, review, out, only_pages=None, bbox=None, grid=50):
    if grid < 0:
        raise ValueError('--grid must be zero or positive')
    if review is None:
        rows = [{'page': image.stem, 'image': image} for image in images(inputs)]
    else:
        rows = read_json(review)['pages']
        if not isinstance(rows, list):
            raise ValueError('Review pages must be a list')
        for row in rows:
            if row['page'] != Path(row['image']).stem:
                raise ValueError(f"Review page does not match image stem: {row['page']}")
    indexed = chapter_pages(rows)
    requested = [name.casefold() for name in only_pages] if only_pages else list(indexed)
    if len(set(requested)) != len(requested):
        raise ValueError('Duplicate --only-pages stem')
    missing = set(requested) - indexed.keys()
    if missing or not requested:
        raise ValueError(f'Missing preview pages: {sorted(missing) or requested}')
    wanted = set(requested)
    selected = [row for key, row in indexed.items() if key in wanted]
    if bbox is not None and len(selected) != 1:
        raise ValueError('--bbox requires exactly one selected page')
    paths = preview_paths(indexed, selected, inputs, out, review)
    diagnostics = {}
    prepared = {}
    if review is not None:
        pending, _, _, _ = prepare_review({'pages': selected}, diagnostics=diagnostics)
        prepared = {image: doc for _, doc, _, image, _ in pending}

    pages = []
    staged = []
    with ExitStack() as cleanup:
        for row in selected:
            image = Path(row['image'])
            doc = prepared[image] if review is not None else read_json(project(image))
            diagnostic = diagnostics.get(image, {})
            boxes = [patch['bbox'] for patch in row.get('mask_refinements', ())]
            view, area = draw_mask_preview(image, doc, boxes, diagnostic, bbox, grid)
            target = paths[image]
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.tmp', delete=False) as temp:
                stage = Path(temp.name)
                cleanup.callback(stage.unlink, missing_ok=True)
                view.save(temp, format='PNG')
            staged.append((stage, target))
            pages.append(dict(page=image.stem, out=str(target), bbox=area,
                              mask_refinement_warnings=diagnostic.get('mask_refinement_warnings', []),
                              leaked_mask_boxes=diagnostic.get('leaked_mask_boxes', [])))
            for field in ('alignment_hints', 'ellipsis_line_hints', 'pending_columns', 'pending_output_columns'):
                if field in diagnostic:
                    pages[-1][field] = diagnostic[field]
        for stage, target in staged:
            os.replace(stage, target)
    return {'pages': pages}


def create_ocr_baseline(inputs, only_pages, out):
    selected = chapter_images(inputs, only_pages)
    pages = pack(selected)['pages']
    for page in pages:
        page['source_image_sha256'] = digest(page['image'])
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Publish the complete baseline exclusively, even for simultaneous creators.
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / 'baseline.json'
        atomic_json(staged, {'schema': 'scanlation.ocr.v1', 'pages': pages})
        staged.chmod(0o444)
        if os.name == 'nt':
            os.rename(staged, path)  # Windows rename fails when the destination exists.
        else:
            os.link(staged, path)
    return {'out': str(path), 'pages': len(pages)}


def evidence_pages(path, schemas):
    data = read_json(path)
    if not isinstance(data, dict) or data.get('schema') not in schemas or not isinstance(data.get('pages'), list):
        raise ValueError(f"Unexpected evidence format: {path}")
    return data['schema'], chapter_pages(data['pages'])


def checked_boxes(boxes):
    if not isinstance(boxes, list):
        raise ValueError('Expected a list of bounding boxes')
    for box in boxes:
        if (not isinstance(box, list) or len(box) != 4
                or not all(type(n) in (int, float) and math.isfinite(n) for n in box)
                or box[0] > box[2] or box[1] > box[3]):
            raise ValueError('Invalid evidence bounding box')
    return {tuple(box) for box in boxes}


def load_ocr_pages(path):
    try:
        _, pages = evidence_pages(path, {'scanlation.ocr.v1'})
        for page in pages.values():
            if not all(re.fullmatch(r'[0-9a-f]{64}', page[field])
                       for field in ('source_sha256', 'source_image_sha256')):
                raise ValueError('Invalid OCR baseline hash')
            if not isinstance(page['regions'], list):
                raise ValueError('Invalid OCR baseline regions')
            checked_boxes([region['bbox'] for region in page['regions']])
        return pages
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f'Invalid OCR baseline: {path}') from exc


def load_applied_history(paths):
    return [evidence_pages(p, {'scanlation.applied.v1', 'scanlation.qc.post.v1'}) for p in paths]


def adopted_history(image, original, history):
    key = image.stem.casefold()
    origin = original['source_sha256']
    head = origin
    excluded = set()
    used = False
    apply_id = None
    for schema, pages in history:
        if key not in pages:
            continue
        step = pages[key]
        if step['source_image_sha256'] != original['source_image_sha256']:
            raise ValueError(f"Different source in applied history: {image.stem}")
        if schema == 'scanlation.qc.post.v1':
            if used or step['ocr_project_sha256'] != origin or step['verified_history'] is not True or step['errors'] != []:
                raise ValueError(f"Invalid starting checkpoint: {image.stem}")
            head = step['project_sha256']
        else:
            if step['before_sha256'] != head or (used and step['parent_apply_id'] != apply_id):
                raise ValueError(f"Discontinuous applied history: {image.stem}")
            head = step['after_sha256']
        excluded.update(checked_boxes(step['excluded_boxes']))
        used = True
        apply_id = step['apply_id']
    return head, excluded, used, apply_id


def verified_exclusions(image, original, current_hash, marker, history):
    head, excluded, used, apply_id = adopted_history(image, original, history)
    if used:
        if not apply_id or apply_id != marker.get('apply_id') or head != current_hash:
            raise ValueError(f'Adopted history does not match current project and marker: {image.stem}')
        return excluded
    if (marker.get('after_sha256') == current_hash and 'excluded_boxes' in marker
            and marker.get('ocr_project_sha256', original['source_sha256']) == original['source_sha256']
            and marker.get('source_image_sha256', original['source_image_sha256']) == original['source_image_sha256']):
        return checked_boxes(marker['excluded_boxes'])
    raise ValueError(f'Cannot verify OCR replacements for {image.stem}; supply the adopted --applied history')


def font_size_report(original, current, excluded, verified):
    originals = {}
    for region in original:
        originals.setdefault(tuple(region['bbox']), []).append(region.get('font_size'))
    counts = Counter(tuple(r['bbox']) for r in current)
    rows = []
    for region in current:
        box = tuple(region['bbox'])
        sizes = originals.get(box, [])
        ocr = sizes[0] if len(sizes) == 1 else None
        value = region.get('font_size')
        row = {'region_id': region['region_id'], 'bbox': box, 'ocr': ocr, 'current': value,
               'translation': region['translation']}
        if box in excluded:
            row['reason'] = 'structural replacement'
        elif len(sizes) != 1 or counts[box] != 1:
            row['reason'] = 'no unique exact OCR box'
        elif not all(type(n) in (int, float) and math.isfinite(n) and n > 0 for n in (ocr, value)):
            row['reason'] = 'missing or invalid font size'
        elif not verified:
            row['reason'] = 'unverified edit history'
        rows.append(row)
    return rows


VERTICAL_PUNCTUATION = str.maketrans({'︙': '……', '︐': '，', '︒': '。', '︑': '、'})
WRITEBACK_MISMATCH = 'Render writeback does not match the pre-render translations'


@lru_cache(maxsize=512)
def writeback_form(text):
    if invalid_break(text):
        return None
    return literal_breaks(text.translate(VERTICAL_PUNCTUATION).replace('││', '——'))


def literal_breaks(text):
    parts = text.split('[BR]')
    positions = set()
    offset = 0
    for part in parts[:-1]:
        offset += len(part)
        positions.add(offset)
    return ''.join(parts), frozenset(positions)


def vertical_ellipsis_form(text):
    """Project only observed plain vertical spellings. Never edit the project."""
    if (not isinstance(text, str) or '…' not in text or re.search('………|…︙|︙…', text)
            or not re.search('(?<!…)…(?!…)', text)):
        return None
    return re.sub('……?', '︙', text).replace('——', '││')


def vertical_ellipsis_cost(old, saved, expected):
    raw = saved.get('translation_raw')
    body = saved['translation']
    if (not expected or saved.get('direction') != 'v' or 'translation_rich' in saved
            or not isinstance(raw, str) or invalid_break(raw)
            or expected != vertical_ellipsis_form(old)):
        return None
    if raw == old and body == expected:
        return 0
    # Raw must add only legal breaks, and the visible form must put them in
    # exactly the same places. Splitting a pair must not create an extra glyph.
    original, breaks = literal_breaks(old)
    actual, added = literal_breaks(raw)
    if (original == actual and breaks < added and body == vertical_ellipsis_form(raw)
            and body.replace('[BR]', '') == expected.replace('[BR]', '')):
        return 1
    return None


def writeback_cost(old, saved, expected=None):
    """Return 0 for exact evidence, 1 for extra breaks, or None for a mismatch."""
    body = saved.get('translation')
    if not isinstance(old, str) or not isinstance(body, str):
        return None
    before, after = writeback_form(old), writeback_form(body)
    if before is None or after is None:
        return None
    plain, breaks = before
    if plain != after[0] or not breaks <= after[1]:
        return vertical_ellipsis_cost(old, saved, expected)
    if breaks < after[1]:
        return 1
    raw = saved.get('translation_raw')
    if old == body or old == raw:
        return 0
    # Only punctuation differs in the visible text. Raw can attest to a fold,
    # but cannot rescue a changed character or a lost boundary in the body.
    evidence = writeback_form(raw) if isinstance(raw, str) else None
    if evidence is not None and plain == evidence[0] and breaks < evidence[1]:
        return 1
    return None


def minimum_cost_writeback(candidates):
    """Map saved indices to pre-render indices, minimizing total candidate cost."""
    owner = {}
    for start in range(len(candidates)):
        # A shortest augmenting path keeps the enlarged matching minimum-cost.
        # Reassigning an occupied saved region refunds its previous edge cost.
        distance = {start: 0}
        parent = {}
        pending = deque([start])
        queued = {start}
        best = math.inf
        end = None
        while pending:
            old = pending.popleft()
            queued.remove(old)
            for saved, cost in candidates[old].items():
                total = distance[old] + cost
                if saved not in owner:
                    if total < best:
                        best, end = total, (old, saved)
                    continue
                other = owner[saved]
                total -= candidates[other][saved]
                if total < distance.get(other, math.inf):
                    distance[other] = total
                    parent[other] = (old, saved)
                    if other not in queued:
                        queued.add(other)
                        pending.append(other)
        if end is None:
            raise ValueError(WRITEBACK_MISMATCH)
        while end is not None:
            old, saved = end
            owner[saved] = old
            end = parent.get(old)
    return owner


def check_render_writeback(pre, current, regions_after):
    before = pre['font_sizes']
    if len(before) != len(current) or len(current) != len(regions_after):
        raise ValueError('Render writeback region count differs from the pre-render scan')
    old_counts = Counter(tuple(row['bbox']) for row in before)
    boxes = [tuple(row['bbox']) for row in current]
    new_counts = Counter(boxes)
    bound = {box: i for i, box in enumerate(boxes) if old_counts[box] == new_counts[box] == 1}
    remaining = [i for i, box in enumerate(boxes) if box not in bound]

    folded = []
    candidates = []
    # One extra fold costs more than every possible bbox tie-break combined.
    fold_weight = len(remaining) + 1
    for old in before:
        box = tuple(old['bbox'])
        expected = old.get('vertical_ellipsis_expected') if pre.get('verified_history') and pre.get('apply_id') else None
        if box in bound:
            saved = bound[box]
            cost = writeback_cost(old['translation'], regions_after[saved], expected)
            if cost is None:
                raise ValueError(WRITEBACK_MISMATCH)
            if cost:
                folded.append(saved)
            continue
        edges = {}
        for saved in remaining:
            cost = writeback_cost(old['translation'], regions_after[saved], expected)
            if cost is not None:
                edges[saved] = cost * fold_weight + int(box != boxes[saved])
        candidates.append(edges)
    for saved, old in minimum_cost_writeback(candidates).items():
        if candidates[old][saved] >= fold_weight:
            folded.append(saved)
    return [f"region {current[i]['region_id']}: engine inserted [BR] during render; inspect column breaks"
            for i in sorted(folded)]


def column_hints(rows):
    """Geometry-only reading prompts. One result per OCR group, never an edit."""
    from statistics import median
    results = []
    for rid, r in enumerate(rows):
        lines = r.get('lines') or []
        if len(lines) < 3 or r.get('direction') != 'v' or abs(float(r.get('angle') or 0)) > 6:
            continue
        parts = sorted((bbox([line]) for line in lines), reverse=True)
        unit = median(c-a for a, b, c, d in parts)
        if unit <= 0:
            continue
        if len(parts) == 3:
            a, b, c = parts
            if (a[0] - b[2] >= .55*unit and
                    abs(b[1]-c[1]) <= .35*unit and abs(a[1]-(b[1]+c[1])/2) >= .55*unit):
                results.append(dict(region_id=rid, right_columns=1, total_columns=3))
            elif (b[0] - c[2] >= .55*unit and
                    abs(a[1]-b[1]) <= .35*unit and abs(c[1]-(a[1]+b[1])/2) >= .55*unit):
                results.append(dict(region_id=rid, right_columns=2, total_columns=3))
            continue
        for i in range(2, len(parts)-1):
            # Two columns on each side avoid promoting leading punctuation to a new balloon.
            a, b, c, d = parts[i-2:i+2]
            if max(abs(a[1]-b[1]), abs(c[1]-d[1])) > .35*unit:
                continue
            offset = abs((a[1]+b[1]-c[1]-d[1])/2) / unit
            gap = (b[0]-c[2]) / unit
            if offset >= .55 or (gap >= .40 and offset >= .20):
                results.append(dict(region_id=rid, right_columns=i, total_columns=len(parts)))
                break
    return results


def column_errors(image, hints, label='region'):
    return [f"{image.stem} {label} {v['region_id']}: unresolved column group "
            f"({v['right_columns']} right of {v['total_columns']}). "
            "Split across both lobes or document column_reason after visual review" for v in hints]


def column_signature(row):
    lines = [[[float(x), float(y)] for x,y in quad] for quad in row['lines']]
    texts = row.get('texts', [])
    payload = [lines, texts, row.get('text', ''.join(texts)), row.get('direction'),
               float(row.get('angle') or 0), row.get('translation_rich')]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def column_binding(marker):
    keys = ('source_image_sha256', 'apply_id', 'after_sha256', 'column_reviews')
    return hashlib.sha256(json.dumps([marker.get(k) for k in keys], sort_keys=True).encode()).hexdigest()


def column_bounds(row, hint):
    parts = sorted((bbox([line]) for line in row['lines']), reverse=True)
    mid = hint['right_columns']
    if not 0 < mid < len(parts):
        raise ValueError('Recheck changed column count')
    return [*bbox(row['lines']), parts[mid-1][0], parts[mid][2]]


def covers_columns(bounds, children):
    if len(children) < 2:
        return False
    x0,y0,x1,y1,right_edge,left_edge = bounds
    seam = (right_edge + left_edge) / 2
    seen = set()
    for child in children:
        text = child.get('translation', '')
        if not isinstance(text, str) or not text.replace('[BR]', '').strip() or invalid_break(text):
            return False
        if not child.get('center') or not valid_lines(child.get('lines')):
            return False
        x,y = child['center']
        box = tuple(bbox(child['lines']))
        if not (x0 <= x <= x1 and y0 <= y <= y1) or box in seen:
            return False
        seen.add(box)
    right, left = bbox(children[0]['lines']), bbox(children[-1]['lines'])
    a,b = children[0]['center'][0], children[-1]['center'][0]
    return (a > seam > b and a > left[2] and b < right[0]
            and right[2] > right_edge and left[0] < left_edge)


def review_columns(original, edits, rows, split, output, additions, previous):
    hints = column_hints(original)
    flagged = {v['region_id'] for v in hints}
    for d in previous:
        if d['action'] == 'single':
            i, = d['output_ids']
            if not 0 <= i < len(original):
                raise ValueError('Stale column group ID')
            if i not in flagged:
                hints.append(dict(region_id=i, right_columns=d['right_columns'], total_columns=d['total_columns']))
    # A split, merge, addition or direction change can itself create a new hit.
    changed = (split or additions or any('merge_into' in v for v in edits.values())
               or any((a.get('direction'),a.get('angle')) != (b.get('direction'),b.get('angle'))
                      for a,b in zip(original,rows)))
    if not hints and not changed and not previous:
        return [], [], []
    after = column_hints(output)
    decisions, missing, new_hits = [], [], []
    positions = {id(row):i for i,row in enumerate(output)}
    covered = set()
    for d in previous:
        if d['action'] != 'split':
            continue
        ids = d['output_ids']
        if any(not 0 <= i < len(rows) for i in ids):
            raise ValueError('Stale split column IDs')
        children = [child for i in ids for child in split.get(i,[rows[i]]) if id(child) in positions]
        if not covers_columns(d['bounds'],children):
            raise ValueError(f'Recheck collapsed column split at input regions {ids}')
        decisions.append(dict(d, scope='carried', output_ids=[positions[id(c)] for c in children]))

    def retain(hint, pos, reason):
        decisions.append(dict(hint, action='single', reason=reason.strip(), output_ids=[pos],
                              signature=column_signature(output[pos]), translation=output[pos].get('translation','')))
        covered.add(pos)

    for hint in hints:
        i = hint['region_id']
        edit = edits.get(i, {})
        reason = edit.get('column_reason')
        if i in split:
            bounds = column_bounds(original[i], hint)
            if all('translation' in s for s in edit['split']) and covers_columns(bounds, split[i]):
                decisions.append(dict(hint, action='split', bounds=bounds, output_ids=[positions[id(r)] for r in split[i]]))
            else:
                missing.append(hint)
        elif not isinstance(reason, str) or not reason.strip():
            missing.append(hint)
        elif 'merge_into' in edit:
            target = positions[id(rows[edit['merge_into']])]
            decisions.append(dict(hint, action='merge', reason=reason.strip(), output_ids=[target]))
        elif id(rows[i]) not in positions:
            decisions.append(dict(hint, action='removed', reason=reason.strip(), output_ids=[]))
        else:
            retain(hint, positions[id(rows[i])], reason)
    if after:
        targets = {id(row):edits.get(i,{}) for i,row in enumerate(rows)}
        for i,children in split.items():
            targets.update((id(row), edit) for row,edit in zip(children,edits[i]['split']))
        if additions:
            targets.update((id(row), edit) for row,edit in zip(output[-len(additions):],additions))
        for hint in after:
            pos = hint['region_id']
            if pos in covered or any(id(output[pos]) == id(rows[q['region_id']]) for q in missing):
                continue
            reason = targets[id(output[pos])].get('column_reason')
            if isinstance(reason,str) and reason.strip():
                retain(dict(hint, scope='output'), pos, reason)
            else:
                new_hits.append(hint)
    return decisions, missing, new_hits


def unresolved_columns(image, doc, source_hash=None, receipt=None):
    rows = regions(doc)
    pending = {q['region_id']:q for q in column_hints(rows)}
    path = applied_marker(image)
    marker = read_json(path) if path.is_file() else {}
    if marker.get('column_reviews') or marker.get('column_binding'):
        binding = column_binding(marker)
        if (marker.get('column_binding') != binding or not marker.get('apply_id')
                or marker.get('source_image_sha256') != (source_hash or digest(image))):
            return [f'{image.stem}: stale column decision']
        if receipt is not None:
            receipt['column_binding'] = binding
        seen = set()
        for d in marker['column_reviews']:
            if d['action'] == 'split':
                ids = d['output_ids']
                if (any(not 0 <= i < len(rows) for i in ids)
                        or not covers_columns(d['bounds'],[rows[i] for i in ids])):
                    return [f'{image.stem}: recheck collapsed column split {ids}']
            if d['action'] != 'single':
                continue
            i, = d['output_ids']
            if (i in seen or not 0 <= i < len(rows) or not d['reason'].strip()
                    or d['signature'] != column_signature(rows[i])):
                return [f'{image.stem} region {i}: recheck changed column group']
            seen.add(i)
            old = d['translation']
            expected = vertical_ellipsis_form(old) if 'translation_rich' not in rows[i] else None
            if writeback_cost(old, rows[i], expected) is None:
                return [f'{image.stem} region {i}: recheck changed column text']
            pending.pop(i, None)
    return column_errors(image, pending.values())



def size_hints(rows, clean):
    """Review nearby upright dialogue on clear paper; never change size or QC status."""
    import numpy as np
    h, w = clean.shape
    plain = []
    for rid, r in enumerate(rows):
        text, size, center = r.get('translation'), r.get('font_size'), r.get('center')
        if not isinstance(text, str) or not re.search(r'[\u3400-\u9fff]', text) or r.get('direction') != 'v':
            continue
        if not isinstance(center, (list,tuple)) or len(center) != 2:
            continue
        if not all(type(t) in (float,int) and math.isfinite(t) for t in (*center,size,r.get('angle',0))):
            continue
        x,y = center
        if size <= 0 or abs(r.get('angle',0)) > 6 or not (0 <= x < w and 0 <= y < h):
            continue
        plain.append((x,y,size,rid,r.get('font_family')))
    plain.sort()
    hints = []
    for j,(x,y,z,rid,font) in enumerate(plain):
        for a,b,c,k,other in plain[j+1:j+9]:
            if a-x > 7*z:
                break
            small, big = sorted((z,c))
            if font != other or big < small * 1.25 or math.hypot(x-a,y-b) > 7*small:
                continue
            count = max(2,math.ceil(max(a-x,abs(y-b)))+1)
            ys, xs = np.linspace(y,b,count).astype(int), np.linspace(x,a,count).astype(int)
            # Require a clear path on two of three parallel traces; tolerate an isolated speck.
            dx,dy = (0,1) if abs(a-x) >= abs(y-b) else (1,0)
            if sum(clean[(ys+t*dy).clip(0,h-1), (xs+t*dx).clip(0,w-1)].min() >= 235
                   for t in (-1,0,1)) >= 2:
                hints.append(dict(region_ids=[rid,k], sizes=[z,c]))
    return hints

def refit_hints(before, after):
    """Only report a same-round decrease; never infer or restore a parent size."""
    def identity(row):
        return (tuple(row['bbox']), row['translation'])
    unique_after = Counter(identity(row) for row in after)
    source_boxes = Counter(tuple(row['bbox']) for row in before)
    saved_boxes = Counter(tuple(row['bbox']) for row in after)
    def pre_key(row):
        key = identity(row)
        box, text = key
        expected = row.get('vertical_ellipsis_expected')
        if (expected and key not in unique_after and source_boxes[box] == saved_boxes[box] == 1
                and expected == vertical_ellipsis_form(text)):
            return box, expected
        return key
    old = {pre_key(row):row for row in before}
    unique = Counter(pre_key(row) for row in before)
    hints = []
    for row in after:
        key = identity(row)
        if row.get('reason') not in ('structural replacement','no unique exact OCR box'):
            continue
        if unique[key] != 1 or unique_after[key] != 1:
            continue
        a,b = old[key].get('current'), row.get('current')
        if all(type(k) in (float,int) and math.isfinite(k) and k > 0 for k in (a,b)) and b < a:
            hints.append(dict(region_id=row['region_id'], before=a, after=b))
    return hints


def baseline_qc(inputs, only_pages, baseline, applied, pre_render):
    _, original_pages = evidence_pages(baseline, {'scanlation.ocr.v1'})
    history = load_applied_history(applied)
    if pre_render and history:
        raise ValueError('Post-render QC takes its adopted history from --pre-render')
    previous = evidence_pages(pre_render, {'scanlation.qc.pre.v1'})[1] if pre_render else {}
    stage = 'post' if pre_render else 'pre'
    report = {'schema': f'scanlation.qc.{stage}.v1', 'pages': []}
    for image in chapter_images(inputs, only_pages):
        key = image.stem.casefold()
        if key not in original_pages:
            raise ValueError(f"Missing OCR baseline page: {image.stem}")
        original = original_pages[key]
        source_hash = digest(image)
        if source_hash != original['source_image_sha256']:
            raise ValueError(f"Source image differs from OCR baseline: {image}")
        path = project(image)
        raw = path.read_bytes()
        doc = json.loads(raw.decode('utf-8-sig'))
        current_hash = hashlib.sha256(raw).hexdigest()
        qc = validate(doc)
        if not qc['errors']:
            qc['errors'].extend(unresolved_columns(image, doc, source_hash))
        saved = regions(doc)
        current = [dict(region_id=i, bbox=bbox(r['lines']), font_size=r.get('font_size'),
                        translation=r.get('translation', '')) for i, r in enumerate(saved)]
        origin = original['source_sha256']
        head, excluded, used, apply_id = adopted_history(image, original, history)
        if pre_render:
            pre = previous.get(key)
            if (not pre or pre['source_image_sha256'] != source_hash or pre['ocr_project_sha256'] != origin
                    or pre['errors'] or Path(pre['project']).resolve() != project(image)):
                raise ValueError(f"No matching pre-render scan: {image}")
            apply_id = pre['apply_id']
            qc['warnings'].extend(check_render_writeback(pre, current, saved))
            excluded = {tuple(box) for box in pre['excluded_boxes']}
            verified = pre['verified_history']
        else:
            verified = head == current_hash
            if used and not verified:
                raise ValueError(f"Applied history does not match current project: {image}")
        if apply_id is not None and read_json(applied_marker(image))['apply_id'] != apply_id:
            raise ValueError(f"Applied evidence belongs to another attempt: {image}")
        rows = font_size_report(original['regions'], current, excluded, verified)
        if not pre_render and verified and apply_id and not qc['errors']:
            for row, region in zip(rows, saved):
                if region.get('direction') == 'v' and 'translation_rich' not in region:
                    expected = vertical_ellipsis_form(row['translation'])
                    if expected:
                        row['vertical_ellipsis_expected'] = expected
        # Without adopted evidence, show possible shrinkage and mark its identity unverified.
        qc['warnings'].extend(font_size_warnings(original['regions'], current, excluded))
        report['pages'].append(dict(qc, page=image.stem, project=str(project(image)),
                                    source_image_sha256=source_hash, ocr_project_sha256=origin,
                                    project_sha256=current_hash, verified_history=verified, apply_id=apply_id,
                                    excluded_boxes=sorted(excluded), font_sizes=rows))
        if pre_render and verified and apply_id and not qc['errors']:
            hints = refit_hints(pre['font_sizes'], rows)
            if hints:
                report['pages'][-1]['refit_hints'] = hints
    return report

def preview_selection(inputs, discovered, only_pages, rendered=None):
    index = chapter_pages({'page': p.stem, 'image': p} for p in discovered)
    wanted = list(index) if only_pages is None else [s.casefold() for s in only_pages]
    if len(set(wanted)) != len(wanted) or not wanted or set(wanted) - index.keys():
        raise ValueError(f'Duplicate, missing or empty page selection: {wanted}')
    roots = set()
    def protect(path):
        path = Path(path)
        root = path if path.is_dir() else path.parent
        roots.update((root.resolve(), path.resolve() if path.is_dir() else path.resolve().parent))

    for path in [*inputs, *discovered, *(rendered or ())]:
        protect(path)
    selected = {key: index[key]['image'] for key in sorted(wanted, key=natural)}
    return discovered, selected, roots


def inpaint_sources(inputs, only_pages, rendered):
    discovered, selected, roots = preview_selection(inputs, images(inputs), only_pages, rendered)
    roots.update((project(image).parent.parent / 'inpainted').resolve() for image in discovered)
    pngs = {}
    for entry in map(Path, rendered or ()):
        if not entry.exists():
            raise ValueError(f'Missing rendered input: {entry}')
        for p in (entry.rglob('*') if entry.is_dir() else [entry]):
            key = p.stem.casefold()
            if not p.is_file() or p.suffix.lower() != '.png' or key not in selected:
                if entry.is_file():
                    raise ValueError(f'Unexpected rendered PNG: {entry}')
                continue
            if key in pngs:
                raise ValueError(f'Duplicate rendered PNG for {p.stem}: {p}')
            pngs[key] = p
            roots.update((p.parent.resolve(), p.resolve().parent))
    paths = []
    for key, image in selected.items():
        folder = project(image).parent.parent / 'inpainted'
        clean = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT
                 and p.stem.casefold() == key + '_inpainted'] if folder.is_dir() else []
        if len(clean) != 1:
            raise ValueError(f'{image.stem}: expected one clean image in {folder}, found {len(clean)}')
        if rendered and key not in pngs:
            raise ValueError(f'{image.stem}: missing rendered PNG')
        roots.update((clean[0].parent.resolve(), clean[0].resolve().parent))
        paths.append([image, clean[0]] + ([pngs[key]] if rendered else []))
    return paths, roots


def inpaint_destination(out, roots):
    name = Path(out).absolute()
    target = name.resolve()
    if os.path.lexists(name) or os.path.lexists(target):
        raise ValueError(f'Output already exists: {name}')
    if os.name == 'nt' and any(':' in part or part.endswith((' ', '.')) or Path(part).is_reserved()
                               for part in name.parts[1:]):
        raise ValueError(f'Invalid Windows output directory: {name}')
    ids = {(s.st_dev, s.st_ino) for root in roots if root.is_dir() for s in [root.stat()]}
    for parent in (*name.parents, target, *target.parents):
        if any(parent.resolve().is_relative_to(root) for root in roots):
            raise ValueError(f'Output inside a protected tree: {name}')
        if parent.is_dir():
            stat = parent.stat()
            if (stat.st_dev, stat.st_ino) in ids:
                raise ValueError(f'Output aliases a protected tree: {name}')
    return target


def inpaint_edits(groups):
    candidates = {}
    for review_path, apply_path, post_path in groups or ():
        raw = Path(review_path).read_bytes()
        review = json.loads(raw.decode('utf-8-sig'))
        receipt = read_json(apply_path)
        if (review['schema'] != 'scanlation.review.v1' or receipt['schema'] != 'scanlation.applied.v1'
                or receipt['review_sha256'] != hashlib.sha256(raw).hexdigest()):
            raise ValueError(f'Edit package does not match apply receipt: {review_path}')
        pages = chapter_pages(review['pages'])
        _, post = evidence_pages(post_path, {'scanlation.qc.post.v1'})
        for key, step in chapter_pages(receipt['pages']).items():
            page = pages[key]
            if page['source_sha256'] != step['before_sha256']:
                raise ValueError(f'{key}: edit package does not match pre-apply project')
            candidates.setdefault(key, []).append((page, step, post.get(key)))
    return candidates


def inpaint_edit_boxes(image, project_hash, candidates):
    if not candidates:
        return {'mode': 'pixels_only'}, []
    marker = read_json(applied_marker(image))
    attempt = marker['apply_id']
    source_hash = digest(image)
    matches = [page for page, step, post in candidates if post and isinstance(attempt, str) and attempt
               and step['apply_id'] == post['apply_id'] == attempt
               and step['source_image_sha256'] == post['source_image_sha256'] == source_hash
               and post['verified_history'] is True and post['errors'] == []
               and post['project_sha256'] == project_hash]
    if len(matches) != 1:
        raise ValueError(f'{image.stem}: expected exactly one current edit record, found {len(matches)}')
    edit = matches[0]
    boxes = [tuple(patch['bbox']) for patch in edit.get('mask_refinements', ())]
    for poly in edit.get('erase_polygons', ()):
        l, t, r, b = map(math.floor, bbox([poly]))
        boxes.append((l, t, r + 1, b + 1))
    return {'mode': 'verified', 'apply_id': attempt}, list(dict.fromkeys(boxes))


def inpaint_rgb(paths):
    from PIL import Image
    views = []
    for i, path in enumerate(paths):
        try:
            with Image.open(path) as src:
                if i == 2 and src.format != 'PNG':
                    raise ValueError('rendered image must be a PNG')
                if views and src.size != views[0].size:
                    raise ValueError(f'expected {views[0].size}, got {src.size}')
                views.append(src.convert('RGB'))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError(f'{paths[0].stem}: {path}: {exc}') from exc
    return views


def inpaint_signals(box, stroke, raw, clean, masked, coverage):
    import numpy as np
    l, t, right, bottom = box
    h, w = clean.shape
    x, y, r, b = max(0,l), max(0,t), min(w,right), min(h,bottom)
    area = np.s_[y:b, x:r]
    available = coverage[area] == 1
    inside = clean[area][available]
    original = raw[area][available & ~masked[area]]
    reasons = []
    if inside.size < 64:
        reasons.append('insufficient_clean')
    if inside.size and ((inside < 245).mean() >= .02 or (inside < 251).mean() >= .15):
        reasons.append('clean_nonwhite')
    elif inside.size:
        dark = (clean[area] < 245) & available
        starts_y = np.r_[0, np.arange((t-y) % 32 or 32, b-y, 32)]
        starts_x = np.r_[0, np.arange((l-x) % 32 or 32, r-x, 32)]
        blocks = np.add.reduceat(dark, starts_y, axis=0, dtype=np.int64)
        if (np.add.reduceat(blocks, starts_x, axis=1) >= 20).any():
            reasons.append('clean_fine_line')
    if original.size >= 64 and ((original < 245).mean() >= .04 or (original < 251).mean() >= .18):
        reasons.append('raw_nonwhite')
    sides = []
    bands = ((l,t-22,right,t-6), (l,bottom+6,right,bottom+22), (l-22,t,l-6,bottom), (right+6,t,right+22,bottom))
    for l, t, right, bottom in bands:
        l, t, right, bottom = max(0,l), max(0,t), min(w,right), min(h,bottom)
        if l < right and t < bottom:
            side = np.s_[t:bottom, l:right]
            pixels = raw[side][(coverage[side] == 0) & ~masked[side]]
            if pixels.size >= 64:
                sides.append(pixels)
    if len(sides) < 2:
        reasons.append('insufficient_sides')
    if sum((s < 245).mean() >= .20 for s in sides) >= (2 if stroke >= .05 else 3):
        reasons.append('outer_band')
    if inside.size and (inside < 254).mean() >= .80 and sum((s < 254).mean() >= .65 for s in sides) >= 2:
        reasons.append('pale_background')
    return reasons


def uncovered_edit(box, crops):
    # Subtract the union of the padded crops, preserving half-open edges.
    remaining = [box]
    for l, t, r, b in crops:
        next_parts = []
        for x, y, right, bottom in remaining:
            a, c, d, e = max(x,l), max(y,t), min(right,r), min(bottom,b)
            if a >= d or c >= e:
                next_parts.append((x,y,right,bottom))
            else:
                next_parts.extend(p for p in ((x,y,right,c), (x,e,right,bottom), (x,c,a,e), (d,c,right,e))
                                  if p[0] < p[2] and p[1] < p[3])
        remaining = next_parts
    return remaining


def inpaint_page(paths, views, candidates, include_all):
    import numpy as np
    image = paths[0]
    project_bytes = project(image).read_bytes()
    project_hash = hashlib.sha256(project_bytes).hexdigest()
    body = page_body(json.loads(project_bytes.decode('utf-8-sig')))
    rows = regions(body)
    evidence, edits = inpaint_edit_boxes(image, project_hash, candidates)
    width, height = views[0].size
    def pad(box):
        l, t, r, b = box
        return [max(0,l-48), max(0,t-48), min(width,r+48), min(height,b+48)]

    owners = [body] if isinstance(body, dict) else rows
    masked = None
    declared = [owner['mask_raw'] for owner in owners if owner.get('mask_raw') is not None]
    if any(not isinstance(value, str) or not value for value in declared):
        raise ValueError('Invalid mask_raw')
    if declared:
        _, mask = decode_mask(shared_mask(body))
        if mask.size != views[0].size:
            raise ValueError('mask_raw dimensions differ from working image')
        masked = np.asarray(mask) != 0
    boxes = []
    coverage = np.zeros((height, width), dtype=np.int32)
    for row in rows:
        l, t, r, b = bbox(row['lines'])
        box = (math.floor(l), math.floor(t), math.ceil(r), math.ceil(b))
        x, y, right, bottom = max(0,box[0]), max(0,box[1]), min(width,box[2]), min(height,box[3])
        if x >= right or y >= bottom:
            raise ValueError(f'Empty region in working image: {box}')
        coverage[y:bottom, x:right] += 1
        boxes.append(box)
    if masked is not None:
        raw, clean = (np.asarray(view).min(axis=2) for view in views[:2])
    linked = [[] for _ in rows]
    separate, shared = [], []
    for edit in edits:
        l, t, r, b = edit
        if not (0 <= l < r <= width and 0 <= t < b <= height):
            raise ValueError(f'Edit box outside working image: {edit}')
        hits = [i for i,(x,y,right,bottom) in enumerate(boxes) if x < r and l < right and y < b and t < bottom]
        if not hits:
            separate.append(edit)
        elif len(hits) == 1:
            linked[hits[0]].append(edit)
        else:
            shared.append(edit)
            for i in hits:
                linked[i].append(boxes[i])
    items = []
    for i, box in enumerate(boxes):
        reasons = ['mask_unavailable'] if masked is None else inpaint_signals(
            box, rows[i].get('stroke_width') or 0, raw, clean, masked, coverage)
        if include_all:
            reasons.append('all')
        if linked[i]:
            reasons.append('mask_edit')
        if reasons:
            items.append(dict(region_id=i, bbox=list(box), crop_bbox=pad(union_box([box, *linked[i]])),
                              reasons=reasons, tiles=[]))
    selected = len(items)
    for edit in shared:
        separate.extend(uncovered_edit(edit, [item['crop_bbox'] for item in items] + [pad(b) for b in separate]))
    for box in dict.fromkeys(separate):
        items.append(dict(region_id=None, bbox=list(box), crop_bbox=pad(box), reasons=['mask_edit'], tiles=[]))
    result = dict(page=image.stem, project_sha256=project_hash, region_count=len(rows), selected_region_count=selected,
                edit_only_count=len(items)-selected, edit_evidence=evidence, items=items)
    if len(views) == 3 and masked is not None:
        hints = size_hints(rows, clean)
        if hints:
            result['size_hints'] = hints
    return result


def padded_box(box, pad, size):
    l, t, r, b = box
    return [max(0, l-pad), max(0, t-pad), min(size[0], r+pad), min(size[1], b+pad)]


def textured_edges(gray, mask, owner, box):
    """Compare aligned inside/outside pixels across each OCR edge."""
    import numpy as np
    l, t, r, b = box
    hits = 0
    for values, ink, valid, start, end, low, high in (
            (gray, mask, owner, l, r, t, b), (gray.T, mask.T, owner.T, t, b, l, r)):
        span = slice(max(0, start), min(end, values.shape[1]))
        for inside, outside in ((low+4, low-8), (high-5, high+7)):
            if min(inside, outside) < 0 or max(inside, outside) >= values.shape[0]:
                continue
            pairs = valid[inside, span] & valid[outside, span] & ink[inside, span] & ~ink[outside, span]
            if pairs.sum() < 32:
                continue
            a, bside = values[inside, span][pairs], values[outside, span][pairs]
            if np.ptp(np.percentile(bside, [5, 95])) >= 24 and ((a < 160) & (bside < 160)).mean() >= 1/3:
                hits += 1
    return hits >= 2


def mask_context(raw, mask, boxes, index):
    import cv2
    import numpy as np
    box = boxes[index]
    l, t, r, b = padded_box(box, 56, raw.size)
    gray = np.asarray(raw.crop((l, t, r, b))).min(axis=2)
    ink = mask[t:b, l:r] != 0
    yy, xx = np.ogrid[t:b, l:r]
    def distance(box):
        x, y, right, bottom = box
        return np.maximum(0, np.maximum(np.maximum(x-xx, xx-right+1), np.maximum(y-yy, yy-bottom+1)))
    delta = distance(box)
    owner = np.ones(ink.shape, dtype=bool)
    for j, other in enumerate(boxes):
        x, y, right, bottom = other
        if j != index and x < r+56 and right > l-56 and y < b+56 and bottom > t-56:
            owner &= delta < distance(other)
    core = owner & (delta == 0)
    seeds = core & ink
    area = seeds.sum()
    if not area:
        return None
    count, labels = cv2.connectedComponents((ink & owner).astype('uint8'), connectivity=8)
    linked = np.zeros(count, dtype='uint8')
    linked[labels[seeds]] = 1
    ring = cv2.distanceTransform(1-linked[labels], cv2.DIST_L2, 5)
    usable = owner & ~ink
    near = gray[usable & (ring > 0) & (ring <= 3)]
    far = gray[usable & (ring >= 10) & (ring <= 22)]
    gap = gray[core & ~ink]
    reasons = []
    if (near.size >= 64 and far.size >= 64 and gap.size >= 128 and
            (near >= 245).mean() >= .40 and (far < 245).mean() >= .25 and (gap < 215).mean() >= .125):
        reasons.append('halo_context')
    fill = area / core.sum()
    if area >= 40000 and fill >= .75:
        varied = (gap.size >= 128 and np.ptp(np.percentile(gap, [5, 95])) >= 24
                  and (gap < 160).mean() >= .20 and far.size >= 64 and (far < 245).mean() >= .48)
        local = (box[0]-l, box[1]-t, box[2]-l, box[3]-t)
        if varied or (fill >= .97 and textured_edges(gray, ink, owner, local)):
            reasons.append('broad_art_mask')
    return reasons


def dash_evidence(raw, mask, boxes, row, index):
    import numpy as np
    vertical = row.get('direction') == 'v'
    angle = float(row.get('angle') or 0)
    if (not vertical and row.get('direction') != 'h') or abs(angle) > 5:
        return None
    last = bbox([row['lines'][-1]])
    low, end, high = (last[0], last[3], last[2]) if vertical else (last[1], last[2], last[3])
    center = round((math.floor(low) + math.ceil(high) - 1) / 2)
    width, height = raw.size if vertical else raw.size[::-1]
    left, right = max(0, center-13), min(width, center+14)
    top, bottom = max(0, math.ceil(end)-8), min(height, math.ceil(end)+144)
    if right-left < 18 or bottom-top < 36:
        return None
    box = (left, top, right, bottom) if vertical else (top, left, bottom, right)
    l, t, r, b = box
    gray = np.asarray(raw.crop(box)).min(axis=2)
    ink = mask[t:b, l:r] != 0
    if not vertical:
        gray, ink = gray.T, ink.T
    best, longest = None, 0
    for x in range(max(8, center-left-4), min(right-left-8, center-left+5)):
        stops = np.flatnonzero(gray[:, x] >= 150)
        if not stops.size or not ink[:8, x].all():
            continue
        length = int(stops[0])
        if length < 30 or length <= longest:
            continue
        covered = ink[:length, x]
        exposed = np.flatnonzero(~covered)
        if exposed.size < 16 or covered[exposed[0]:].any():
            continue
        stroke = gray[:length]
        flanks = ((stroke[:, x-8:x-4] >= 235).mean() + (stroke[:, x+5:x+9] >= 235).mean()) / 2
        widths = (stroke[:, x-4:x+5] < 150).sum(axis=1)
        if flanks < .80 or ((widths >= 2) & (widths <= 7)).mean() < .85:
            continue
        axis = left + x
        candidate = [axis-4, top, axis+5, top+length] if vertical else [top, axis-4, top+length, axis+5]
        if any(j != index and a < candidate[2] and c > candidate[0] and b < candidate[3] and d > candidate[1]
               for j, (a, b, c, d) in enumerate(boxes)):
            continue
        best, longest = candidate, length
    return best


def mask_risk_page(image, hashes):
    import numpy as np
    from PIL import Image
    data = project(image).read_bytes()
    body = page_body(json.loads(data.decode('utf-8-sig')))
    rows = regions(body)
    image_data = image.read_bytes()
    hashes[image] = hashlib.sha256(image_data).hexdigest()
    hashes[project(image)] = hashlib.sha256(data).hexdigest()
    with Image.open(io.BytesIO(image_data)) as source:
        raw = source.convert('RGB')
    mask = None
    owners = [body] if isinstance(body, dict) else rows
    declared = [owner['mask_raw'] for owner in owners if 'mask_raw' in owner]
    if rows or declared:
        if any(not isinstance(value, str) or not value for value in declared):
            raise ValueError('Invalid mask_raw')
        _, mask = decode_mask(shared_mask(body))
        if mask.size != raw.size:
            raise ValueError('mask_raw dimensions differ from working image')
        pixels = np.asarray(mask)
    boxes = []
    for row in rows:
        if not math.isfinite(float(row.get('angle') or 0)):
            raise ValueError('Nonfinite OCR angle')
        l, t, r, b = bbox(row['lines'])
        box = [math.floor(l), math.floor(t), math.ceil(r), math.ceil(b)]
        x, y, right, bottom = padded_box(box, 0, raw.size)
        if l >= r or t >= b or x >= right or y >= bottom:
            raise ValueError(f'Empty region in working image: {box}')
        boxes.append(box)
    items, crops, unassessed = [], [], []
    for i, box in enumerate(boxes):
        reasons = mask_context(raw, pixels, boxes, i)
        if reasons is None:
            unassessed.append(i)
            continue
        evidence = dash_evidence(raw, pixels, boxes, rows[i], i)
        if evidence:
            reasons.append('uncovered_dash')
        if reasons:
            bounds = padded_box(union_box([box, evidence]) if evidence else box, 48, raw.size)
            item = dict(region_id=i, bbox=box, crop_bbox=bounds, reasons=reasons, tiles=[])
            if evidence:
                item['evidence_bbox'] = evidence
            items.append(item)
            source = raw.crop(bounds)
            overlay = source.copy()
            overlay.paste((255, 30, 42), mask=mask.crop(bounds).point(lambda v: (v*116+127)//255))
            crops.append((source, overlay))
    page = dict(page=image.stem, project_sha256=hashes[project(image)], region_count=len(rows),
                selected_region_count=len(items), scan_status='scanned' if rows else 'no_regions',
                unassessed_region_ids=unassessed, items=items)
    hints = column_hints(rows)
    if hints:
        page['column_hints'] = hints
    return crops, page


def risk_images(inputs):
    found = set()
    def discover(path, ancestors):
        actual = path.resolve(strict=True)
        if 'manga_translator_work' in (part.casefold() for part in actual.parts):
            return
        if actual in ancestors:
            raise ValueError(f'Input directory loop: {path}')
        if path.is_dir():
            for child in path.iterdir():
                if child.name.casefold() != 'manga_translator_work' and (child.is_dir() or child.suffix.lower() in IMAGE_EXT):
                    discover(child, ancestors | {actual})
        elif path.suffix.lower() in IMAGE_EXT:
            found.add(path)
    for entry in inputs:
        discover(Path(entry).resolve(strict=True), set())
    return sorted(found, key=natural)


def mask_risk_preview(inputs, out, only_pages=None):
    from PIL import Image
    discovered, selected, roots = preview_selection(inputs, risk_images(inputs), only_pages)
    bindings = {}
    for image in discovered:
        path = project(image)
        for location in (image, path, path.parent, path.parent.parent, path.parent.parent/'inpainted'):
            bindings[location] = location.resolve()
            actual = bindings[location]
            roots.add(actual.parent if location in (image, path) else actual)
    destination = inpaint_destination(out, roots)
    versions = {Path(p): inpaint_file_version(Path(p)) for p in inputs}
    jobs, hashes = [], {}
    for image in selected.values():
        try:
            for path in [image, project(image)]:
                versions[path] = inpaint_file_version(path)
            jobs.append(mask_risk_page(image, hashes))
        except (ValueError, OSError, AttributeError, KeyError, TypeError, Image.DecompressionBombError) as exc:
            raise ValueError(f'{image.stem}: {exc}') from exc
    return publish_previews(jobs, ['RAW', 'RAW+MASK'], out, destination, roots, versions, hashes, bindings)


def inpaint_sheets(jobs, columns, stage, destination, risk=False):
    from PIL import Image, ImageDraw, ImageFont
    n = len(columns)
    border = int(risk)
    prefix = 'mask-risk' if risk else 'inpaint'
    tile_width, tile_height = (1536 - 2*border - 4*(n-1)) // n, 2400 - 40
    sheets = []
    canvas = Image.new('RGB', (1536,2400), 'white')
    cjk_font = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc'
    font = ImageFont.truetype(str(cjk_font), 13) if cjk_font.is_file() else ImageFont.load_default(size=13)
    width = y = 0
    def flush():
        filename = f'{prefix}-{len(sheets)+1:03}.png'
        canvas.crop((0,0,width,y)).save(stage / filename)
        sheets.append(dict(path=str(destination / filename), width=width, height=y))

    for paths, page in jobs:
        if not page['items']:
            continue
        views = None if risk else inpaint_rgb(paths)
        for index, item in enumerate(page['items']):
            l, t, r, b = item['crop_bbox']
            parts = [(x,top,min(r,x+tile_width),min(b,top+tile_height))
                     for top in range(t,b,tile_height) for x in range(l,r,tile_width)]
            label = 'edit' if item['region_id'] is None else f"id {item['region_id']}"
            for k, (x,top,right,bottom) in enumerate(parts, 1):
                w, h = right-x, bottom-top
                if y and y + h + 40 > 2400:
                    flush()
                    canvas = Image.new('RGB', (1536,2400), 'white')
                    width = y = 0
                draw = ImageDraw.Draw(canvas)
                title = f"{page['page']}  {label}  {item['bbox']}  {k}/{len(parts)}"
                legend = ' | '.join(columns)
                draw.text((0,y), title, fill='black', font=font)
                if all(draw.textlength(col, font=font) <= w for col in columns):
                    for i, col in enumerate(columns):
                        draw.text((i*(w+4),y+17), col, fill='black', font=font)
                else:
                    draw.text((0,y+17), legend, fill='black', font=font)
                src = (x,top,right,bottom)
                source_box = (x-l, top-t, right-l, bottom-t) if risk else src
                for i, view in enumerate(paths[index] if risk else views):
                    left = border + i*(w+4)
                    if border:
                        draw.rectangle((left-1, y+35, left+w, y+36+h), outline=(90,90,90))
                    canvas.paste(view.crop(source_box), (left, y+36))
                item['tiles'].append(dict(sheet=len(sheets)+1, src_bbox=list(src), row_y=y))
                width = min(1536, max(width, 2*border+n*w+4*(n-1), math.ceil(max(draw.textlength(title, font=font),
                                                                        draw.textlength(legend, font=font)))+2))
                y += h + 40
    if y:
        flush()
    return sheets


def inpaint_file_version(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def inpaint_preview(inputs, out, rendered=None, only_pages=None, include_all=False, edits=None):
    from PIL import Image
    paths, roots = inpaint_sources(inputs, only_pages, rendered)
    destination = inpaint_destination(out, roots)
    if include_all and len(paths) != 1:
        raise ValueError('--all requires exactly one selected page')
    columns = ['RAW', 'INPAINTED'] + (['RENDERED'] if rendered else [])
    try:
        candidates = inpaint_edits(edits)
        jobs = []
        versions = {}
        for group in paths:
            image = group[0]
            try:
                records = candidates.get(image.stem.casefold())
                for path in [*group, project(image), *([applied_marker(image)] if records else [])]:
                    versions[path] = inpaint_file_version(path)
                page = inpaint_page(group, inpaint_rgb(group), records, include_all)
            except (ValueError, OSError, AttributeError, KeyError, TypeError, Image.DecompressionBombError) as exc:
                raise ValueError(f'{image.stem}: {exc}') from exc
            jobs.append((group, page))
    except AttributeError as exc:
        raise ValueError(f'Invalid edit evidence: {exc}') from exc
    return publish_previews(jobs, columns, out, destination, roots, versions)


def publish_previews(jobs, columns, out, destination, roots, versions, hashes=None, bindings=None):
    risk = hashes is not None
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / 'sheets'
        stage.mkdir()
        sheets = inpaint_sheets(jobs, columns, stage, destination, risk)
        for path, version in versions.items():
            if inpaint_file_version(path) != version or (risk and path in hashes and digest(path) != hashes[path]):
                raise ValueError(f'Input changed while preparing previews: {path}')
        if bindings and any(path.resolve() != actual for path, actual in bindings.items()):
            raise ValueError('Input alias changed while preparing previews')
        if inpaint_destination(out, roots) != destination:
            raise ValueError(f'Output directory changed: {out}')
        if risk and os.name != 'nt':
            # POSIX rename may replace an empty directory published by a concurrent scan.
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            if sys.platform == 'darwin':
                rc = libc.renamex_np(os.fsencode(stage), os.fsencode(destination), 4)  # RENAME_EXCL
            elif hasattr(libc, 'renameat2'):
                rc = libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(destination), 1)  # NOREPLACE
            else:
                raise ValueError('Atomic exclusive directory publication unavailable')
            if rc:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err), destination)
        else:
            stage.rename(destination)  # Windows directory rename publishes exclusively.
    schema = 'scanlation.mask-risk-preview.v1' if risk else 'scanlation.inpaint-preview.v1'
    return dict(schema=schema, columns=columns, pages=[page for _,page in jobs], sheets=sheets)


def preflight(repo_root=REPO,check_ps=False):
    repo=Path(repo_root).resolve(); python=interpreter(repo)
    report={'python':str(python),'python_exists':python.exists(),'repository_config_read':False}
    if python.exists():
        probe="""import importlib, json, sys
deps={}
for package in ('torch','cv2','PIL.Image','numpy','dotenv','fontTools.ttLib'):
    try: importlib.import_module(package)
    except Exception as exc: deps[package]=str(exc)
result=dict(dependency_errors=deps,python_version=sys.version.split()[0],cuda=False)
if 'torch' not in deps:
    import torch
    result.update(torch=torch.__version__,cuda=torch.cuda.is_available(),cuda_build=torch.version.cuda,
                  gpu=torch.cuda.get_device_name(0) if torch.cuda.is_available() else None)
print(json.dumps(result))"""
        try:
            p=subprocess.run([str(python),'-B','-X','utf8','-I','-c',probe],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=90)
        except (OSError, subprocess.TimeoutExpired) as e:
            p=subprocess.CompletedProcess([],1,'',str(e))
        try:
            if p.returncode: raise ValueError('Probe failed')
            report['gpu']=json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError,IndexError): report['gpu']={'error':p.stderr[-1500:]}
    report['model_files']=[]
    for folder in dict.fromkeys((repo/'models',repo/'.venv/Lib/site-packages/manga_translator/models',
                                 python.parent/'Lib/site-packages/manga_translator/models',repo/'manga_translator/models')):
        if folder.exists():
            report['model_files'] += [{'path':str(p),'bytes':p.stat().st_size} for p in folder.rglob('*') if p.is_file() and p.suffix in ('.pt','.pth','.onnx','.safetensors','.ckpt')]
    report['models_verified_loadable']=False
    report['result_writable']=os.access(repo/'result' if (repo/'result').exists() else repo,os.W_OK)
    if check_ps:
        candidates=[]
        if os.environ.get('PHOTOSHOP_PATH'): candidates.append(Path(os.environ['PHOTOSHOP_PATH']))
        for key in ('ProgramFiles','ProgramFiles(x86)'):
            root=Path(os.environ.get(key,r'C:\Program Files'))/'Adobe'
            if root.exists(): candidates.extend(root.glob('*/Photoshop.exe'))
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe') as k: candidates.append(Path(winreg.QueryValue(k,None)))
                except OSError: pass
        except ImportError: pass
        report['photoshop']=[str(p) for p in dict.fromkeys(candidates) if p.is_file()]
        report['psd_mode']='--psd' if report['photoshop'] else '--psd-script-only'
        report['photoshop_execution_verified']=False
    report['readiness']=readiness(report,cpu_default())
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('preflight'); p.add_argument('--repo-root',default=str(REPO)); p.add_argument('--check-ps',action='store_true')
    p.add_argument('--require-ready',action='store_true')
    p=sub.add_parser('fonts'); p.add_argument('--text',default='')
    p=sub.add_parser('prepare-configs'); p.add_argument('--work-dir',required=True); p.add_argument('--repo-root',default=str(REPO)); g=p.add_mutually_exclusive_group(); g.add_argument('--psd',action='store_true'); g.add_argument('--psd-script-only',action='store_true'); p.add_argument('--font'); p.add_argument('--format',choices=['png','jpg','webp'],default='png')
    for k in ('system-fonts','no-gpu','auto-optimize-breaks'): p.add_argument('--'+k,action='store_true')
    p.set_defaults(no_gpu=None)
    for name in ('pack-review','qc-check','ocr-baseline'):
        p=sub.add_parser(name); p.add_argument('--input',nargs='+',required=True); p.add_argument('--only-pages',nargs='+')
        if name=='pack-review': p.add_argument('--out',required=True); p.add_argument('--series-glossary'); p.add_argument('--only-missing-output'); p.add_argument('--require-psd', action='store_true')
        elif name=='ocr-baseline':
            p.add_argument('--out', required=True)
        else:
            p.add_argument('--strict', action='store_true')
            p.add_argument('--baseline')
            p.add_argument('--applied', nargs='+', default=[])
            p.add_argument('--pre-render')
    p = sub.add_parser('inpaint-preview')
    p.add_argument('--input', dest='inputs', nargs='+', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--rendered', nargs='+')
    p.add_argument('--only-pages', nargs='+')
    p.add_argument('--all', dest='include_all', action='store_true')
    p.add_argument('--edits', nargs=3, action='append', metavar=('REVIEW', 'APPLY', 'POST'))
    p = sub.add_parser('mask-preview')
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--input', dest='inputs', nargs='+')
    source.add_argument('--review', '--r')
    p.add_argument('--out', required=True)
    p.add_argument('--only-pages', nargs='+')
    p.add_argument('--bbox', nargs=4, type=int, metavar=('X0', 'Y0', 'X1', 'Y1'))
    p.add_argument('--grid', type=int, default=argparse.SUPPRESS)
    p.add_argument('--risk', action='store_true')
    p=sub.add_parser('apply-review'); p.add_argument('--review',required=True); p.add_argument('--series-glossary'); p.add_argument('--only-pages',nargs='+')
    p.add_argument('--ocr-baseline'); p.add_argument('--applied', nargs='+', default=[])
    for k in ('keep-font-size','keep-rich-text','raw-breaks','no-backup','fit-dialogue','record-edits'): p.add_argument('--'+k,action='store_true')
    p=sub.add_parser("record-page")
    p.add_argument("--output", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--stage", required=True, choices=["extracted","reviewed","rendered","accepted","needs_review","preserved"])
    p.add_argument("--png"); p.add_argument("--psd"); p.add_argument("--note",default="")
    p.add_argument("--rounds", type=int, default=0); p.add_argument("--require-psd",action="store_true")
    p=sub.add_parser("resume-status")
    p.add_argument("--output",required=True); p.add_argument("--input",nargs="+",required=True)
    p.add_argument("--require-psd",action="store_true")
    a=vars(parser.parse_args()); cmd=a.pop('cmd'); code=0
    if cmd=='preflight':
        required=a.pop('require_ready')
        result=preflight(**a)
        code=int(required and not result['readiness']['ready'])
    elif cmd=='fonts': result=font_report(**a)
    elif cmd=="record-page":
        from page_evidence import record_page
        result=record_page(**a)
    elif cmd=="resume-status":
        from page_evidence import next_stage
        result=[{"image":str(img),"next":next_stage(a["output"],img,a["require_psd"])} for img in images(a["input"])]
    elif cmd=='prepare-configs': result={'generated':list(prepare(**a))}
    elif cmd=='pack-review':
        dest=a.pop('out'); a['inputs']=a.pop('input'); result=pack(**a); atomic_json(dest,result); result={'out':dest,'pages':len(result['pages'])}
    elif cmd=='inpaint-preview':
        try:
            result=inpaint_preview(**a)
        except RuntimeError as exc:  # Path.resolve can report a link loop.
            raise ValueError(str(exc)) from exc
    elif cmd=='mask-preview':
        if a.pop('risk'):
            if a.pop('review') is not None or a.pop('bbox') is not None or 'grid' in a:
                parser.error('--risk requires --input and is incompatible with --review, --bbox and --grid')
            try:
                result = mask_risk_preview(**a)
            except RuntimeError as exc:
                raise ValueError(str(exc)) from exc
        else:
            result = mask_preview(**a)
    elif cmd=='ocr-baseline':
        result=create_ocr_baseline(a['input'], a['only_pages'], a['out'])
    elif cmd=='apply-review':
        raw = Path(a['review']).read_bytes()
        a['review'] = json.loads(raw.decode('utf-8-sig'))
        result = apply(**a)
        if a['record_edits']:
            result['review_sha256'] = hashlib.sha256(raw).hexdigest()
    elif a['baseline']:
        result = baseline_qc(a['input'], a['only_pages'], a['baseline'], a['applied'], a['pre_render'])
        code = int(any(p['errors'] or (a['strict'] and p['warnings']) for p in result['pages']))
    else:
        if a['applied'] or a['pre_render']:
            raise ValueError('--applied and --pre-render require --baseline')
        result={'pages':[]}; strict=a.pop('strict')
        for image in images(a['input'],a['only_pages']):
            path=project(image)
            if path.exists():
                doc=read_json(path)
                check=validate(doc)
                if not check['errors']:
                    check['errors'].extend(unresolved_columns(image, doc))
            else:
                check={'errors':['missing project'],'warnings':[]}
            result['pages'].append({'page':image.stem,**check})
            if check['errors'] or (strict and check['warnings']): code=1
        if not result['pages']: code=1; result['errors']=['no input images']
    print(json.dumps(result,ensure_ascii=False,indent=2)); return code

if __name__=='__main__':
    try: sys.exit(main())
    except (ValueError,OSError,KeyError,TypeError) as e:
        print(json.dumps({'error':str(e)},ensure_ascii=False),file=sys.stderr); sys.exit(2)
