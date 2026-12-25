"""Split only the audited historical ZIP. No engine bytes go into public output."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import zipfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
FULL = "MangaScanlation-Offline-CUDA13-0035318.zip"
FULL_SHA = "16d2f025c2e5d31902e1fafc3f3ecd76f5ccf905f88073828ce6a13940226466"
ENGINE = "manga-translator-cuda13.0-v3.0.4.7z."
VOLUMES = [(2086666240, "4f72b385ec988ddeb38eb58ba4f25d94c886b7f0236c14871bbea701e6807f29"),
           (1106016445, "ac25fd2e8d6136ea451cf561c73776fa219e08d617a29c0e971be2bf4dad588e")]
PARTS = ["MangaScanlation-01-Join.zip", "MangaScanlation-02-LaMa.zip",
         "MangaScanlation-03-MangaJaNai-NC-SA.zip"]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def describe(path):
    return dict(name=path.name, size=path.stat().st_size, sha256=digest(path))


def offset(f, info):
    if info.compress_type != zipfile.ZIP_STORED or info.flag_bits & 9:
        raise ValueError("Only unencrypted, stored ZIP entries without data descriptors")
    f.seek(info.header_offset)
    header = f.read(30)
    if header[:4] != b"PK\x03\x04":
        raise ValueError("Invalid ZIP header")
    return f.tell() + sum(struct.unpack_from("<HH", header, 26))


def hash_span(f, length, dest=None):
    sha = hashlib.sha256()
    while length:
        block = f.read(min(length, 1024 * 1024))
        if not block:
            raise EOFError("Truncated input")
        if dest:
            dest.write(block)
        sha.update(block)
        length -= len(block)
    return sha.hexdigest()


def build(source, out, cc, color, template):
    if digest(source) != FULL_SHA:
        raise ValueError("Unexpected source; refuse to split unaudited files")
    if digest(cc) != '58032a8173195237068ab02d429948bc3233d8e6858d1b9ddfdc47e3bbc3d847':
        raise ValueError("Use the LICENSE file from the upstream 1.0.0 tag")
    out.mkdir(parents=True, exist_ok=False)
    catalog = json.loads((BASE/"model-hashes.json").read_text())
    manifest = dict(name=FULL, size=source.stat().st_size, sha256=FULL_SHA, parts=[], segments=[])
    entries = manifest["segments"]
    paths = [out/n for n in PARTS]
    with zipfile.ZipFile(source) as original, source.open("rb") as raw:
        with zipfile.ZipFile(paths[1], "x", zipfile.ZIP_DEFLATED, compresslevel=2) as lama, \
             zipfile.ZipFile(paths[2], "x", zipfile.ZIP_DEFLATED, compresslevel=2) as manga:
            for target in (lama, manga):
                target.write(BASE/"MODELS.md", "MODELS.md")
            manga.write(cc, "CC-BY-NC-SA-4.0.txt")
            for name, sha in catalog.items():
                data = color.read_bytes() if "IllustrationJaNai" in name else original.read("offline/models/" + name)
                if hashlib.sha256(data).hexdigest() != sha:
                    raise ValueError(name)
                (lama if name.startswith("inpainting/") else manga).writestr(name, data)
        manifest["parts"].extend(describe(p) for p in paths[1:])
        with zipfile.ZipFile(paths[0], "x", zipfile.ZIP_DEFLATED, compresslevel=2) as first:
            for name in ("Assemble.ps1", "Start.cmd", "README.txt"):
                data = (HERE/name).read_text(encoding="utf-8-sig").replace("\n", "\r\n")
                first.writestr(name, data.encode("ascii" if name.endswith(".cmd") else "utf-8-sig"))
            first.write(BASE.parent/"LICENSE", "LICENSE")
            first.write(BASE/"MODELS.md", "MODELS.md")
            first.writestr("FONT-LICENSES.txt", original.read("manga-scanlation/portable-fonts/OFL.txt"))
            first.write(cc, "CC-BY-NC-SA-4.0.txt")
            template_index = json.loads((template/"manifest.json").read_bytes())
            if template_index["offline"]:
                raise ValueError("Use a clean skill-only installation kit")
            for name, sha in template_index["files"].items():
                path = Path(name)
                if (path.is_absolute() or ".." in path.parts or
                    (name not in {"Setup.cmd","Setup.ps1","PrepareOffline.ps1","README.md","LICENSE"}
                     and not name.startswith("manga-scanlation/")) or
                    path.suffix.lower() not in {".md",".ps1",".py",".json",".txt",".otf",".ttf",".cmd",""}):
                    raise ValueError("Unapproved template file: " + name)
                if digest(template/path) != sha:
                    raise ValueError("Template file changed: " + name)
                first.write(template/path, "Kit/" + name)
            first.write(template/"manifest.json", "Kit/manifest.json")
            manifest["template"] = digest(template/"manifest.json")
            manifest["models"] = catalog
            manifest["notices"] = {"MODELS.md": digest(BASE/"MODELS.md"), "CC-BY-NC-SA-4.0.txt": digest(cc)}
            cursor = 0

            def gap(stop):
                if stop < cursor:
                    raise ValueError("Unexpected ZIP order")
                if stop == cursor:
                    return
                if stop-cursor > 2*1024*1024:
                    raise ValueError("Unexpected embedded data outside the approved files")
                raw.seek(cursor)
                name = f"frames/{len(entries):02}.bin"
                with first.open(name, "w") as dest:
                    sha = hash_span(raw, stop-cursor, dest)
                entries.append(dict(kind="local",name=name,sha256=sha,size=stop-cursor))

            for info in original.infolist():
                if info.filename.startswith("manga-scanlation/portable-fonts/") and info.filename.endswith((".ttf",".otf")):
                    pos = offset(raw, info)
                    gap(pos)
                    sha = template_index["files"][info.filename]
                    if hashlib.sha256(original.read(info)).hexdigest() != sha:
                        raise ValueError("Historical font changed")
                    entries.append(dict(kind="font", name=info.filename, sha256=sha, size=info.file_size))
                    cursor = pos + info.file_size
                elif info.filename.startswith("offline/models/"):
                    name = info.filename.removeprefix("offline/models/")
                    pos = offset(raw, info)
                    gap(pos)
                    entries.append(dict(kind="zip", name=name, sha256=catalog[name], size=info.file_size,
                                        part=PARTS[1 if name.startswith("inpainting/") else 2]))
                    cursor = pos + info.file_size
                elif info.filename == "offline/engine.7z":
                    pos = offset(raw, info)
                    if pos != 692659753 or info.file_size != sum(n for n,_ in VOLUMES):
                        raise ValueError("Unexpected engine span")
                    gap(pos)
                    raw.seek(pos)
                    for i,(size,sha) in enumerate(VOLUMES,1):
                        part = dict(name=ENGINE+f"{i:03d}",size=size,sha256=sha)
                        if hash_span(raw,size) != sha:
                            raise ValueError("Not the expected upstream split archive")
                        entries.append(dict(kind="volume",**part))
                        manifest["parts"].append(part)
                    cursor = raw.tell()
            if cursor != 3885342438 or len(manifest["parts"]) != 4:
                raise ValueError("Engine exclusion could not be verified")
            gap(manifest["size"])
            if sum(row["size"] for row in entries) != manifest["size"]:
                raise ValueError("Incomplete output plan")
            first.writestr("parts.json",json.dumps(manifest,indent=2))
    for p in paths:
        with zipfile.ZipFile(p) as z:
            if z.testzip():
                raise ValueError("Damaged part")
    (out/"SHA256SUMS.txt").write_text("".join(f"{digest(p)}  {p.name}\n" for p in paths),encoding="ascii")
    print([describe(p) for p in paths])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("cc_license",type=Path)
    parser.add_argument("color",type=Path)
    parser.add_argument("template",type=Path)
    a = parser.parse_args()
    build(a.source,a.out,a.cc_license,a.color,a.template)
