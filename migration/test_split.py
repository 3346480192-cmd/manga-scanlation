"""Offline integration probes. All fake parts are tiny and stay in a temp folder."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from split import build_parts as split


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return split.describe(path)


class BoundaryTests(unittest.TestCase):
    def test_short_read_fails(self):
        with self.assertRaises(EOFError):
            split.hash_span(io.BytesIO(b"x"), 2)

    def test_no_unverified_source_is_split(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            src = root/"foreign.zip"
            src.write_bytes(b"unverified data")
            with self.assertRaisesRegex(ValueError, "unaudited"):
                split.build(src, root/"out", root/"license", root/"color", root/"template")
            self.assertFalse((root/"out").exists())

    def test_compressed_entries_cannot_be_treated_as_raw_bytes(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("engine", b"untrusted bytes")
            with self.assertRaises(ValueError):
                split.offset(buf, z.getinfo("engine"))


@unittest.skipUnless(os.name == "nt","Windows deployment script")
class SplitTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="组装 test ")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.join = self.root/"Join"
        self.join.mkdir()
        self.script = self.join/"Assemble.ps1"
        self.script.write_text((HERE/"split"/"Assemble.ps1").read_text(encoding="utf8"), encoding="utf-8-sig")
        notices = {key: write(self.join/key,b"notice")["sha256"] for key in ("MODELS.md","CC-BY-NC-SA-4.0.txt")}
        volumes = {}
        for device in ("cpu","cuda12.6","cuda13.0","rocm7.2.1"):
            volumes[device] = [write(self.root/f"manga-translator-{device}-v3.0.4.7z.{j:03d}",
                                     f"vol-{device}-{j}".encode()) for j in range(1,2 if device=="cpu" else 3)]
        template = self.join/"Kit"
        sha = write(template/"SKILL.md",b"sample")["sha256"]
        index = dict(files={"SKILL.md":sha},volumes=volumes,offline=None)
        h = write(template/"manifest.json",json.dumps(index).encode())["sha256"]
        models = {}
        parts = []
        for name, key in zip(split.PARTS[1:], ("inpainting/lama_large_512px.ckpt",
                "upscaling/mangajanai/2x_IllustrationJaNai_V1_ESRGAN_120k.pth")):
            data = key.encode()
            with zipfile.ZipFile(self.root/name,"w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(key,data)
            models[key] = hashlib.sha256(data).hexdigest()
            parts.append(split.describe(self.root/name))
        meta = dict(sha256=split.FULL_SHA,size=3885356364,template=h,models=models,notices=notices,
                    parts=parts+volumes["cuda13.0"],segments=[])
        write(self.join/"parts.json",json.dumps(meta).encode())

    def run_script(self,*args,ok=True):
        exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        proc = subprocess.run([exe,"-NoProfile","-ExecutionPolicy","RemoteSigned","-File",self.script,*args],
                              cwd=self.root, capture_output=True, timeout=40)
        self.assertEqual(proc.returncode==0,ok,proc.stdout+proc.stderr)

    def test_all_variants_and_volume_order(self):
        for variant in ("cpu","cuda12.6","cuda13.0","rocm7.2.1"):
            with self.subTest(variant=variant):
                self.run_script("-Variant",variant)
                folder = self.join/("MangaScanlation-Full-"+variant)
                index = json.loads((folder/"manifest.json").read_bytes())
                engine = (folder/"offline/engine.7z").read_bytes()
                self.assertEqual(engine, b"".join(f"vol-{variant}-{i}".encode()
                                  for i in range(1,2 if variant=="cpu" else 3)))
                self.assertEqual(index["offline"],variant+"-v3.0.4")
                self.assertEqual(sum(k.startswith("offline/models/") for k in index["files"]),2)
                for name, sha in index["files"].items():
                    self.assertEqual(split.digest(folder/name),sha.lower())
        self.run_script("-Variant","cpu",ok=False)

    def test_standard_does_not_consume_the_noncommercial_archive(self):
        (self.root/split.PARTS[2]).rename(self.root/"unused")
        self.run_script("-Variant","cpu","-SkipUpscale")
        offline = self.join/"MangaScanlation-Standard-cpu/offline"
        self.assertFalse((offline/"models/upscaling").exists())
        self.assertTrue((offline/"models/inpainting/lama_large_512px.ckpt").exists())

    def test_corruption_and_license_changes_do_not_publish(self):
        archive = self.root/split.PARTS[1]
        orig = archive.read_bytes()
        archive.write_bytes(b"X"+orig[1:])
        self.run_script("-Variant","cpu",ok=False)
        self.assertFalse((self.join/"MangaScanlation-Full-cpu").exists())
        archive.write_bytes(orig)
        (self.join/"MODELS.md").write_bytes(b"changed")
        self.run_script("-Variant","cpu",ok=False)
        self.assertFalse((self.join/"MangaScanlation-Full-cpu").exists())

    def test_historical_mode_rejects_incomplete_reconstruction(self):
        self.run_script("-Variant","original",ok=False)
        self.assertFalse((self.join/split.FULL).exists())
