"""Windows installation binding. No engine imports or searches from the task cwd."""
import json
import os
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
LEGACY = Path(r"D:\manga-translator-ui")
PYTHONS = (".venv/Scripts/python.exe", "packaging/python/python.exe", "python/python.exe", "runtime/python.exe",
           "python_embeded/python.exe", "venv/Scripts/python.exe")


def binding(skill=SKILL):
    path = skill / "runtime.local.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(data, dict) or type(data.get("schema")) is not int or data.get("schema") != 1
            or not isinstance(data.get("engine"), str) or not Path(data["engine"]).is_absolute()
            or type(data.get("cpu")) is not bool):
        raise ValueError("Invalid runtime.local.json; rerun setup")
    return data


def engine_root(explicit=None, skill=SKILL):
    raw = explicit or os.environ.get("SCANLATION_ENGINE") or binding(skill).get("engine") or LEGACY
    root = Path(raw).expanduser()
    if not root.is_absolute() and (os.name == "nt" or explicit or os.environ.get("SCANLATION_ENGINE")):
        raise ValueError("SCANLATION_ENGINE must be an absolute installation path")
    return root.resolve()


def interpreter(root):
    return next((root / name for name in PYTHONS if (root / name).is_file()), root / PYTHONS[0])


def cpu_default():
    return os.environ.get("SCANLATION_CPU", "1" if binding().get("cpu") else "0") == "1"


def readiness(report, cpu):
    """Static inventory for the presets. A successful render is a separate test."""
    errors = []
    gpu = report.get("gpu", {})
    if not report["python_exists"]:
        errors.append("engine_python_missing")
    elif not gpu or gpu.get("error") is not None or gpu.get("dependency_errors"):
        errors.append("python_dependencies")
    if not cpu and not gpu.get("cuda"):
        errors.append("cuda_unavailable")
    if not report["result_writable"]:
        errors.append("result_not_writable")
    names = {Path(m["path"]).name.lower() for m in report["model_files"] if m["bytes"] > 0}
    required = {"detection": "detect-20241225.ckpt", "ocr": "ocr_ar_48px.ckpt",
                "inpainting": "lama_large_512px.ckpt"}
    missing = [key for key, name in required.items() if name not in names]
    scales = sorted(n for n in names if n.startswith("2x_mangajanai_") and n.endswith(".pth"))
    if missing:
        errors.append("model_files_missing")
    return dict(ready=not errors, errors=errors, mode="cpu" if cpu else "gpu",
                missing_models=missing, grayscale_2x=scales, verified_inference=False)


PREFERRED = {
    "dialogue": ("ChillRoundGothic_Medium.ttf", "ChillRoundGothic_Regular.ttf",
                 "LXGWMarkerGothic-Regular.ttf", "KNMaiyuan-Regular.ttf", "msyh.ttc"),
    "quiet": ("ChillRoundGothic_Light.otf", "ChillRoundGothic_Regular.ttf", "KNMaiyuan-Regular.ttf"),
    "emphasis": ("ChillRoundGothic_Bold.ttf", "NotoSerifCJKsc-Bold.otf", "NotoSerifCJKsc-Black.otf",
                 "FrexSansGB-Bold.ttf", "msyhbd.ttc"),
    "aside": ("LXGWWenKaiGB-Regular.ttf", "LXGWWenKaiGB-Medium.ttf", "NotoSerifCJKsc-Regular.otf",
              "NotoSerifCJKsc-Light.otf", "LXGWMarkerGothic-Regular.ttf", "simsun.ttc"),
    "sfx": ("Yozai-Medium.ttf", "Xiaolai-Regular.ttf", "ZCOOLKuaiLe-Regular.ttf", "STXINGKA.TTF"),
}


def font_dirs(skill=SKILL):
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    return (skill / "portable-fonts", local / "Microsoft/Windows/Fonts",
            Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")


def font_report(text="", directories=None):
    """Only inspect known families, and load glyph tables only on explicit request."""
    paths = {}
    for folder in dict.fromkeys(directories or font_dirs()):
        if folder.is_dir():
            for path in folder.iterdir():
                if path.suffix.lower() in {".ttf", ".otf", ".ttc"} and path.is_file():
                    paths.setdefault(path.name.casefold(), path.resolve())
    from PIL import ImageFont
    report = {"roles": {}, "missing": [], "unusable": {}, "missing_glyphs": {}}
    checked = {}
    for role, names in PREFERRED.items():
        choices = report["roles"][role] = []
        for name in names:
            path = paths.get(name.casefold())
            if path is None:
                report["missing"].append(name)
                continue
            if path not in checked:
                checked[path] = False
                try:
                    ImageFont.truetype(str(path), 32)
                    if text:
                        from fontTools.ttLib import TTFont
                        with TTFont(path, fontNumber=0, lazy=True) as f:
                            cmap = f.getBestCmap() or {}
                            missing = sorted({c for c in text.replace("[BR]", "") if not c.isspace()
                                              and cmap.get(ord(c)) in (None, ".notdef")})
                        if missing:
                            report["missing_glyphs"][name] = "".join(missing)
                            continue
                    checked[path] = True
                except Exception as exc:
                    report["unusable"][name] = str(exc)
            if checked[path]:
                choices.append(str(path))
    report["missing"] = sorted(set(report["missing"]))
    return report
