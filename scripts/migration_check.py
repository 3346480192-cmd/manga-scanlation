"""Exercise one local comic fixture using the normal guard and real review pipeline."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import unicodedata

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from scanlation_runtime import engine_root, font_report, interpreter

SOURCE = "こんにちは"
TARGET = "你好呀"


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def fixture(path, font):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (1200, 1650), "white")
    d = ImageDraw.Draw(image)
    d.rectangle((50, 50, 1149, 1599), outline="black", width=7)
    outline = [(round(895 + 160*math.cos(math.radians(a))),
                round(476 + 332*math.sin(math.radians(a)))) for a in range(132, 477)]
    d.line([(718, 844), *outline, (718, 844)], fill="black", width=6, joint="curve")
    for i, c in enumerate(SOURCE):
        d.text((895, 282 + 94*i), c, font=ImageFont.truetype(font, 83), anchor="mm", fill="black")
    d.ellipse((85, 1060, 1120, 1280), fill="#dddddd")
    d.polygon([(170, 783), (183, 433), (406, 603), (612, 433), (642, 782)],
              fill="black")
    d.ellipse((162, 590, 650, 1100), fill="black")
    for x in (311, 510):
        d.arc((x-51, 755, x+51, 846), 180, 360, fill="white", width=12)
    d.arc((376, 844, 440, 918), 0, 180, fill="white", width=9)
    image.save(path)


def check_pixels(src, clean, final):
    from PIL import Image, ImageChops
    images = [Image.open(path).convert("RGB") for path in (src, clean, final)]
    if any(im.size != (1200, 1650) for im in images):
        raise ValueError("Unexpected output size")
    crop = (815, 206, 975, 716)
    ink = [sum(im.crop(crop).convert("L").histogram()[:145]) for im in images]
    diff = ImageChops.difference(images[1], images[2]).getbbox()
    if (min(ink[0], ink[2]) < 300 or ink[1] > 0.05 * ink[0] or not diff
            or diff[0] < crop[0] or diff[1] < crop[1] or diff[2] > crop[2] or diff[3] > crop[3]):
        raise ValueError(f"Review fixture: dark pixels={ink}, lettering={diff}")
    for im in images[1:]:
        change = ImageChops.difference(images[0], im)
        if any(change.crop(box).getbbox() for box in ((0,0,700,1650),(0,860,1200,1650))):
            raise ValueError("Unexpected drawing change outside speech bubble")
    return {"dark_pixels": ink, "lettering_bounds": diff}


def upscale_fixtures(img, folder):
    from PIL import Image
    folder.mkdir()
    with Image.open(img) as source:
        gray = source.convert("L").resize((320, 440), Image.Resampling.LANCZOS)
    gray.save(folder / "001.png")
    # Strongly separated channels exercise the color-model path, not a gray RGB file.
    Image.merge("RGB", (gray, gray.point(lambda x: x * .36),
                        gray.point(lambda x: (255-x) * .65))).save(folder / "002.png")


def check_upscale_output(folder):
    from PIL import Image
    results = {}
    for name in ("001.png", "002.png"):
        matches = list(folder.rglob(name))
        if len(matches) != 1:
            raise ValueError(f"Expected one upscale output {name}, found {len(matches)}")
        with Image.open(matches[0]) as im:
            im.load()
            if im.size != (640,880) or im.convert("L").getextrema()[1] - im.convert("L").getextrema()[0] < 60:
                raise ValueError(f"Unexpected or blank 2x image: {name}")
            if name == "002.png":
                r, _, b = im.convert("RGB").split()
                from PIL import ImageChops
                if ImageChops.difference(r,b).getextrema()[1] < 60:
                    raise ValueError("Color was lost during upscaling")
            results[name] = {"width": im.width, "height": im.height,
                             "sha256": hashlib.sha256(matches[0].read_bytes()).hexdigest()}
    return results


def run(out, result, check_upscale=False):
    engine = engine_root()
    py = interpreter(engine)
    if not py.is_file() or not py.samefile(sys.executable):
        raise ValueError(f"Use this interpreter: {py}")
    cmd = [str(py), "-B", "-X", "utf8"]
    def step(name, *args, guard=False):
        tools = ["-I", str(SCRIPTS / "run_local_guarded.py")] if guard else [str(SCRIPTS / "scanlation_helper.py")]
        log = out / (name + (".log" if guard else ".json"))
        start = time.perf_counter()
        with log.open("wb") as stdout, (out / (name + ".stderr")).open("wb") as stderr:
            rc = subprocess.run(cmd + tools + list(map(str, args)), stdout=stdout, stderr=stderr, cwd=out).returncode
        result["steps"][name] = {"seconds": round(time.perf_counter()-start, 3), "exit": rc}
        print(name, rc, flush=True)
        if rc:
            raise RuntimeError(f"{name} failed; see {log} and {name}.stderr")
        if not guard:
            return json.loads(log.read_bytes())

    info = step("environment", "preflight")
    result["mode"] = info["readiness"]["mode"]
    # The engine may use compatible renamed weights. Smoke-test actual inference
    # in this case, but never bypass a broken interpreter or an unavailable GPU.
    failures = set(info["readiness"]["errors"]) - {"model_files_missing"}
    if failures:
        raise RuntimeError(f"Check environment.json: {sorted(failures)}")
    fonts = font_report(SOURCE + TARGET)
    save(out / "fonts.json", fonts)
    choices = fonts["roles"]["dialogue"]
    if not choices:
        raise RuntimeError("Missing usable Chinese/Japanese font; see fonts.json")
    font = next((p for p in choices if Path(p).name == "LXGWMarkerGothic-Regular.ttf"), choices[0])
    result["font"] = font
    img = out/"input"/"001.png"
    img.parent.mkdir()
    fixture(img, font)
    cfg = out/"configs"
    step("configs", "prepare-configs", "--work-dir", cfg, "--font", font)
    if check_upscale:
        upscale_fixtures(img, out/"small")
        step("upscale", "local", "-i", out/"small", "-o", out/"large",
             "--config", cfg/"upscale_only.json", "-v", guard=True)
        result["upscale"] = check_upscale_output(out/"large")
    step("extract", "local", "-i", img, "--config", cfg/"extract_raw.json", "-v", guard=True)
    base = out/"baseline.json"
    args = ("--input", img)
    step("baseline-receipt", "ocr-baseline", *args, "--out", base)
    step("risk", "mask-preview", *args, "--risk", "--out", out/"risk")
    pack = out/"pack.json"
    step("pack-receipt", "pack-review", *args, "--out", pack)
    doc = json.loads(pack.read_bytes())
    page, = doc["pages"]
    region, = page["regions"]
    result["ocr"] = region["text"]
    if "".join(unicodedata.normalize("NFKC", region["text"]).split()) != SOURCE:
        raise ValueError("Unexpected OCR on test bubble: " + region["text"])
    region.update(translation=TARGET, font_family=font, direction="v", alignment="center")
    review = out/"review.json"
    save(review, doc)
    step("preview", "mask-preview", "--review", review, "--out", out/"preview")
    step("apply", "apply-review", "--review", review, "--record-edits", "--fit-dialogue")
    step("repack", "pack-review", *args, "--out", out/"after-apply.json")
    qc = ("qc-check", *args, "--baseline", base)
    step("pre", *qc, "--applied", out/"apply.json")
    rendered = out/"rendered"
    step("render", "local", "-i", img, "-o", rendered, "--config", cfg/"render_from_json.json", "-v", guard=True)
    post = step("post", *qc, "--pre-render", out/"pre.json")
    checked, = post["pages"]
    if checked["errors"]:
        raise ValueError(str(checked["errors"]))
    result["warnings"] = checked["warnings"]
    final, = rendered.rglob("001.png")
    clean = img.parent/"manga_translator_work/inpainted/001_inpainted.png"
    tri = step("tri", "inpaint-preview", *args, "--all", "--rendered", final, "--out", out/"tri",
               "--edits", review, out/"apply.json", out/"post.json")
    if (not tri["sheets"] or not list((out/"tri").glob("*.png"))
            or tri["pages"][0]["edit_evidence"]["mode"] != "verified"):
        raise ValueError("No visual inspection sheet")
    result.update(check_pixels(img, clean, final))
    result["sha256"] = {str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in (img, Path(page["project"]), clean, final, base, out/"post.json")}
    result["pipeline_verified"] = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check-upscale", action="store_true")
    options = parser.parse_args()
    out = options.out.resolve()
    if out.is_relative_to(engine_root()):
        raise ValueError("Choose an output outside the engine")
    out.mkdir(parents=True, exist_ok=False)
    result = {"steps": {}, "pipeline_verified": False, "visual_status": "needs_review"}
    start = time.perf_counter()
    try:
        run(out, result, options.check_upscale)
    except Exception as exc:
        result["error"] = str(exc)
        print(exc, file=sys.stderr)
        return 1
    finally:
        result["seconds"] = round(time.perf_counter() - start, 3)
        save(out/"result.json", result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
