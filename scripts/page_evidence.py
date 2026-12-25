"""Versioned evidence for local engine renders and per-page delivery."""
import hashlib
import json
import os
from pathlib import Path

from scanlation_helper import atomic_json, digest, project, read_json, regions, unresolved_columns


def geometry_key(image, config):
    return {"image": digest(image), "project": digest(project(image)), "config": digest(config)}


def binding(lines, translation):
    return ([[[float(x), float(y)] for x, y in quad] for quad in lines], translation)


def verified_boxes(data, image, config):
    if not isinstance(data, dict) or data.get("inputs") != geometry_key(image, config):
        raise ValueError("Render inputs have changed")
    items = data["regions"]
    expected = regions(read_json(project(image)))
    if len(items) != len(expected):
        raise ValueError("Render region count changed")
    for record, region in zip(items, expected):
        if binding(record["lines"], record["translation"]) != binding(region["lines"], region["translation"]):
            raise ValueError("Render region order or content changed")
        import math
        points = record["dst_points"]
        flat = points[0] if len(points) == 1 else points
        if len(flat) != 4 or not all(len(p) == 2 and all(math.isfinite(v) for v in p) for p in flat):
            raise ValueError("Missing render coordinates")
    return items


def receipt_path(output, image):
    key = hashlib.sha256(str(image.resolve()).casefold().encode()).hexdigest()
    return Path(output) / ".scanlation" / (key + ".json")


def file_hash(path):
    return digest(path) if path and Path(path).is_file() else None


def record_page(output, image, stage, png=None, psd=None, rounds=0, note="", require_psd=False):
    image = Path(image).resolve()
    if stage != "preserved" and not project(image).is_file():
        raise ValueError("Missing project")
    if stage in {"rendered", "accepted", "needs_review"} and not file_hash(png):
        raise ValueError("Missing rendered image")
    if stage == "preserved" and file_hash(png) != digest(image):
        raise ValueError("Preserved delivery must match source bytes")
    if psd and not file_hash(psd):
        raise ValueError("Missing PSD")
    if not 0 <= rounds <= 2:
        raise ValueError("Expected zero to two repair rounds")
    decisions = {}
    if stage == 'accepted':
        pending = unresolved_columns(image, read_json(project(image)), receipt=decisions)
        if pending:
            raise ValueError('; '.join(pending))
    dest = receipt_path(output, image)
    try:
        source = os.path.relpath(image, Path(output).resolve())
    except ValueError:
        source = str(image)
    data = {"source": source, "image_sha256": digest(image), "project_sha256": file_hash(project(image)),
            "stage": stage, "rounds": rounds, "note": note, "require_psd": require_psd,
            "png": str(Path(png).resolve()) if png else None, "png_sha256": file_hash(png),
            "psd": str(Path(psd).resolve()) if psd else None, "psd_sha256": file_hash(psd)}
    data.update(decisions)
    atomic_json(dest, data)
    return data


def next_stage(output, image, require_psd=False):
    path = receipt_path(output, image)
    if not path.exists():
        return "verify_existing" if project(image).exists() else "extract"
    data = read_json(path)
    if data["image_sha256"] != digest(image):
        return "extract"
    if data["stage"] != "preserved":
        if not project(image).exists():
            return "extract"
        if data["project_sha256"] != digest(project(image)):
            return "qc_and_render"
    if data["stage"] == "extracted":
        return "translate"
    if data["stage"] == "reviewed":
        return "qc_and_render"
    if not file_hash(data["png"]) or data["png_sha256"] != file_hash(data["png"]):
        return "copy_original" if data["stage"] == "preserved" else "qc_and_render"
    if data["stage"] == "rendered":
        return "visual_review"
    if data["stage"] == "needs_review":
        return "report_issue" if data["rounds"] >= 2 else "repair"
    if data["stage"] == "accepted":
        decisions = {}
        pending = unresolved_columns(image, read_json(project(image)), data["image_sha256"], decisions)
        if pending or decisions.get('column_binding') != data.get('column_binding'):
            return "visual_review"
    if data["stage"] != "preserved" and (require_psd or data["require_psd"]):
        if not file_hash(data["psd"]) or data["psd_sha256"] != file_hash(data["psd"]):
            return "export_psd"
    return "complete"
