"""Reproducible packaging inputs. Never walk profiles, task folders or an engine."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/"scripts"))
from scanlation_runtime import PYTHONS

# Unmodified split archives from the upstream release, joined in order.
RELEASE = "cuda13.0-v3.0.4"
PARTS = (
    (2086666240, "4f72b385ec988ddeb38eb58ba4f25d94c886b7f0236c14871bbea701e6807f29"),
    (1106016445, "ac25fd2e8d6136ea451cf561c73776fa219e08d617a29c0e971be2bf4dad588e"),
)
VARIANTS = {
    "cpu": [(1412901459, "d31bd4d2c2eb19be44d04b8603c55eef8dab0cd55453d1af955fc96ee5faabc1")],
    "cuda12.6": [(2086666240, "55b5e477a4e3f72bd37d9969c4c7be82f2638e1ae0b8ac328c9a22935637d5b2"),
                 (917139823, "8ef96855539e4de109203e17ce01c6c275f2cf02412831dd888eb0ff84f50599")],
    "cuda13.0": PARTS,
    "rocm7.2.1": [(2086666240, "395dbf60c2b680aa79729735307e0443291ccc169201d9d2a30b73e08851d5f9"),
                  (881924680, "13ff91616ffd6547b79e808df3ef1b8353b06f92e99ec7e1f2b8f5fca1978f55")],
}


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fonts(source, target):
    from fontTools.ttLib import TTFont
    target.mkdir()
    credits = []
    for name, expected in json.loads((HERE/"font-hashes.json").read_text()).items():
        path = source / name
        if digest(path) != expected:
            raise ValueError(f"Unverified font: {name}")
        with TTFont(path, lazy=True) as face:
            names = face["name"]
            license_text = names.getDebugName(13) or ""
            copyright_text = names.getDebugName(0)
            if not copyright_text or "SIL Open Font License, Version 1.1" not in license_text:
                raise ValueError(f"Missing OFL or copyright: {name}")
            credits.extend([name, copyright_text, license_text, ""])
        shutil.copyfile(path, target/name)
    (target/"OFL.txt").write_text("\n".join(credits) + "\n" + (HERE/"OFL.txt").read_text(encoding="utf8"),
                                 encoding="utf8", newline="\n")


def join_engine(volumes, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as out:
        for n, (size, expected) in enumerate(PARTS, 1):
            part = volumes/f"manga-translator-{RELEASE}.7z.{n:03}"
            if part.stat().st_size != size or digest(part) != expected:
                raise ValueError(f"Invalid upstream volume: {part}")
            with part.open("rb") as src:
                shutil.copyfileobj(src, out, 1024*1024)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def add_weights(source, kit):
    for relative, expected in json.loads((HERE/"model-hashes.json").read_text()).items():
        file = source/relative
        if not file.resolve().is_relative_to(source.resolve()) or digest(file) != expected:
            raise ValueError(f"Model does not match checked public weight: {relative}")
        dest = kit/"offline"/"models"/relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, dest)
        if digest(dest) != expected:
            raise ValueError(f"Weight changed while copying: {relative}")
    shutil.copyfile(HERE/"MODELS.md", kit/"offline"/"MODELS.md")


def build(output, source, volumes, trial=False, models=None):
    if output.exists() or output.with_suffix(".sha256").exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    revision = git("rev-parse", "HEAD").decode().strip()
    manifest = {"revision": "trial" if trial else revision, "interpreters": PYTHONS,
                "volumes": {kind: [{"size": n, "sha256": h} for n, h in rows] for kind, rows in VARIANTS.items()},
                "offline": RELEASE if volumes else None}
    if not trial and git("status", "--porcelain", "-uno", "--", ".").strip():
        raise RuntimeError("Commit or revert pending tracked changes before creating a release")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        kit = Path(tmp)/"kit"
        skill = kit/"manga-scanlation"
        names = git("ls-tree", "-r", "--name-only", revision, "--", ".").decode().splitlines()
        required = {"scripts/scanlation_runtime.py", "scripts/migration_check.py", "tests/test_migration.py",
                    "scripts/runtime.ps1", "references/windows-migration.md", "SKILL.md",
                    "scripts/run_local_guarded.py", "scripts/scanlation_helper.py"}
        if trial:
            names.extend(required)
        for name in sorted(set(names)):
            f = Path(name)
            if not (name in {"SKILL.md", "LICENSE"} or (len(f.parts)==2 and
                    f.suffix in {"scripts": [".py", ".ps1"], "tests": [".py"], "configs": [".json"],
                                 "references": [".md"]}.get(f.parts[0], []))):
                continue
            target = skill / f
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (ROOT/name).read_bytes().replace(b"\r\n", b"\n") if trial else git("show", f"{revision}:./{name}")
            target.write_bytes(data)
        if missing := sorted(n for n in required if not (skill/n).is_file()):
            raise ValueError(f"Required files missing from package: {missing}")
        shutil.copyfile(skill/"LICENSE", kit/"LICENSE")
        for name in ("README.md","Setup.cmd","Setup.ps1","PrepareOffline.ps1"):
            data = (HERE/name).read_text(encoding="utf-8-sig")
            if name != "README.md":
                data = data.replace("\n", "\r\n")
            (kit/name).write_bytes(data.encode("utf-8-sig" if name.endswith(".ps1") else "utf8"))
        fonts(source, skill/"portable-fonts")
        if volumes:
            join_engine(volumes, kit/"offline/engine.7z")
        if models:
            add_weights(models, kit)
        manifest["files"] = {p.relative_to(kit).as_posix():digest(p) for p in sorted(kit.rglob("*")) if p.is_file()}
        (kit/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
        built = Path(tmp)/"kit.zip"
        with zipfile.ZipFile(built,"x",allowZip64=True) as archive:
            for name in [*manifest["files"], "manifest.json"]:
                archive.write(kit/name, name, compress_type=zipfile.ZIP_STORED if name.endswith(".7z")
                              else zipfile.ZIP_DEFLATED, compresslevel=3)
        with zipfile.ZipFile(built) as archive:
            if archive.testzip() is not None:
                raise ValueError("Corrupt ZIP")
        built.rename(output)
    line = f"{digest(output)}  {output.name}"
    output.with_suffix(".sha256").write_text(line+"\n", encoding="utf8")
    print(line)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--fonts", type=Path, required=True)
    p.add_argument("--volumes", type=Path)
    p.add_argument("--models", type=Path, help="Optional exact public weights for private noncommercial use")
    p.add_argument("--trial", action="store_true")
    a = p.parse_args()
    build(a.out, a.fonts, a.volumes, a.trial, a.models)
