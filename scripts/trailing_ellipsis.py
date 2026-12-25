"""Locate a confirmed, separately printed six-dot ellipsis on white paper."""
import base64
import hashlib
import io
import json
import math

from PIL import Image, ImageOps, ImageStat


def components(patch, threshold):
    bw = patch.convert("L").point([1 if value < threshold else 0 for value in range(256)])
    if bw.histogram()[1] > .18 * patch.width * patch.height:
        return []
    padded = ImageOps.expand(bw, border=1, fill=0)
    bits = bytearray(padded.tobytes())
    w = padded.width
    neighbors = (-w-1, -w, -w+1, -1, 1, w-1, w, w+1)
    dots = []
    start = bits.find(b"\x01")
    while start != -1:
        stack = [start]
        bits[start] = 0
        top, left = divmod(start, w)
        right, bottom, count = left, top, 0
        while stack:
            at = stack.pop()
            y, x = divmod(at, w)
            left, right = min(x, left), max(x, right)
            top, bottom = min(y, top), max(y, bottom)
            count += 1
            for offset in neighbors:
                nearby = at + offset
                if bits[nearby]:
                    bits[nearby] = 0
                    stack.append(nearby)
        dots.append((left-1,top-1,right,bottom,count))
        start = bits.find(b"\x01", start+1)
    return dots


def white(image, box):
    sample = image.crop(box)
    darkest = min(lo for lo, _ in sample.getextrema())
    # White printed paper can carry a faint compression fringe. A dark
    # contour or a consistently grey tone still excludes this strip.
    return darkest >= 246 or (darkest >= 224 and min(ImageStat.Stat(sample).mean) >= 246)


def locate(image, box, em, obstacles):
    left, top, _, bottom = box
    x0, y0 = max(0, math.floor(left-1.55*em)), max(0, math.floor(top-.45*em))
    x1, y1 = math.floor(left-.08*em), min(image.height, math.ceil(min(bottom+.4*em,top+3.5*em)))
    if x1 <= x0 or y1 <= y0:
        return []
    dots = []
    for l,t,r,b,n in components(image.crop((x0,y0,x1,y1)),145):
        w,h = r-l,b-t
        if (max(2,em*.055) <= min(w,h) and max(w,h) <= em*.25 and .74 <= w/h <= 1.34
                and n >= .52*w*h and l > 0 and t > 0 and r < x1-x0 and b < y1-y0):
            dots.append((l,t,r,b))
    dots.sort()
    columns = []
    for x, y, xx, yy in dots:
        dot = (x+x0, y+y0, xx+x0, yy+y0)
        center = (dot[0]+dot[2])/2
        if columns and abs(center - (columns[-1][0][0]+columns[-1][0][2])/2) <= max(1.5,.045*em):
            columns[-1].append(dot)
        else:
            columns.append([dot])
    matches = []
    for column in columns:
        if len(column) != 6:
            continue
        column.sort(key=lambda d:d[1])
        centers = [(b+d)/2 for a,b,c,d in column]
        pitch = [b-a for a,b in zip(centers,centers[1:])]
        diameters = [max(c-a,d-b) for a,b,c,d in column]
        if (abs(centers[0]-top) > .5*em or max(diameters) > 1.4*min(diameters)
                or min(pitch) < 1.4*min(diameters) or max(pitch) > 3.4*max(diameters)
                or max(pitch) > 1.27*min(pitch)):
            continue
        expanded = []
        for a,b,c,d in column:
            pad = max(2, round(em*.035))
            rect = [a-pad,b-pad,c+pad,d+pad]
            l,t,r,bt = rect
            cy = (b+d)//2
            if (l < 0 or t < 0 or r >= left or bt >= image.height
                or any(max(l,o[0]) <= min(r-1,o[2]) and max(t,o[1]) <= min(bt-1,o[3]) for o in obstacles)
                or not all(white(image, strip) for strip in
                    ((l,t,r,t+1),(l,bt-1,r,bt),(l,t,l+1,bt),(r-1,t,r,bt),
                     (r-1,cy-1,math.ceil(left),cy+2)))):
                break
            expanded.append(rect)
        if len(expanded) == 6:
            margin = max(5, math.ceil(1.6*max(diameters)))
            strip = [min(d[0] for d in column)-margin,column[0][1]-margin,
                     max(d[2] for d in column)+margin,column[-1][3]+margin]
            l,t,r,b = strip
            if (l < 0 or t < 0 or r >= left or b > image.height or any(
                    max(l,o[0]) < min(left,o[2]+1) and max(t,o[1]) < min(b,o[3]+1) for o in obstacles)):
                continue
            paper = image.crop(strip)
            # Exclude any independent artwork even a single dark pixel inside
            # the proposed continuous patch. Check the antialiased ink as well.
            if any(len(components(paper,threshold)) != 6 for threshold in (145,216)):
                continue
            for a,bt,c,d in expanded:
                paper.paste((255,255,255),(a-l,bt-t,c-l,d-t))
            if white(paper,(0,0,paper.width,paper.height)):
                matches.append((expanded,strip))
    return matches[0] if len(matches) == 1 else []


def decode_mask(data):
    raw = base64.b64decode(data.split(",")[-1], validate=True)
    with Image.open(io.BytesIO(raw)) as encoded:
        return encoded.convert("L")


def journal_file(folder, lines):
    points = [[[float(v) for v in point] for point in line] for line in lines]
    key = hashlib.sha256(json.dumps(points,separators=(",",":")).encode()).hexdigest()
    return folder / (key[:20] + ".json")


def mask_additions(image_path, mask_raw, marked, boxes, protected, regions, journal, source_hash):
    records = [{"page": image_path.stem, "region_id": i, "status": "review", "boxes": []} for i, _ in marked]
    proofs = []
    if not mask_raw:
        return records, proofs
    with Image.open(image_path) as source:
        if "A" in source.getbands() or "transparency" in source.info:
            return records, proofs
        image = source.convert("RGB")
    current = None
    for record, (index, em) in zip(records, marked):
        if not isinstance(em, (int,float)) or not math.isfinite(em) or em < 8:
            continue
        # The final source column sets both the horizontal and vertical anchor.
        lines = regions[index]["lines"]
        last = min(lines,key=lambda line:sum(p[0] for p in line)/len(line))
        xs,ys = zip(*last)
        anchor = [min(xs),min(ys),max(xs),max(ys)]
        other_columns = [[min(p[0] for p in line),min(p[1] for p in line),max(p[0] for p in line),max(p[1] for p in line)]
                         for line in lines if line is not last]
        found = locate(image, anchor, em, boxes[:index]+boxes[index+1:]+protected+other_columns)
        if not found:
            continue
        rects, strip = found
        if current is None:
            current = decode_mask(mask_raw)
            if current.size != image.size:
                return records, proofs
        # A second application must keep an already verified clean cache.
        missing = []
        for rect in rects:
            ink = image.crop(rect).convert("L").tobytes()
            coverage = current.crop(rect).tobytes()
            if any(v < 240 and m < 255 for v,m in zip(ink,coverage)):
                missing.append(rect)
        record.update(status="cleaned" if missing else "covered", boxes=missing)
        if missing:
            record["strip"] = strip
            encoded = io.BytesIO()
            current.crop(strip).save(encoded,format="PNG")
            proof = {"box":strip, "source_sha256":source_hash, "lines":lines,
                     "before":base64.b64encode(encoded.getvalue()).decode("ascii")}
            proofs.append((journal_file(journal,lines),proof))
    return records, proofs


def restore_kept(mask_raw, kept, regions, journal, source_hash):
    restores = []
    current = None
    for i in kept:
        path = journal_file(journal,regions[i]["lines"])
        if not path.is_file() or not mask_raw:
            continue
        proof = json.loads(path.read_text(encoding="utf-8"))
        if proof.get("source_sha256") != source_hash or proof.get("lines") != regions[i]["lines"]:
            continue
        box = proof["box"]
        before = decode_mask(proof["before"])
        if current is None:
            current = decode_mask(mask_raw)
        area = current.crop(box)
        if before.size != area.size:
            raise ValueError("Invalid ellipsis restoration dimensions")
        # Preserve later edits to pixels that no longer carry our fill.
        area.paste(before, (0,0), area.point([0]*255 + [255]))
        restores.append((box,area))
    return restores
