"""Run separately from the portable skill tests: python -m unittest discover -s migration."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import build_kit


class PackagingTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.part = self.root / f"manga-translator-{build_kit.RELEASE}.7z.001"
        self.part.write_bytes(b"part-one")
        self.dest = self.root / "kit/offline/engine.7z"

    def test_reject_same_size_wrong_payload(self):
        with patch.object(build_kit, "PARTS", [(8, hashlib.sha256(b"part-two").hexdigest())]):
            with self.assertRaises(ValueError):
                build_kit.join_engine(self.root, self.dest)

    def test_join_preserves_exact_order(self):
        second = self.part.with_suffix(".002")
        second.write_bytes(b"part-two")
        parts = [(8, build_kit.digest(p)) for p in (self.part, second)]
        with patch.object(build_kit, "PARTS", parts):
            build_kit.join_engine(self.root, self.dest)
        self.assertEqual(self.dest.read_bytes(), b"part-onepart-two")

    def test_extra_files_excluded_and_corruption_stops_copy(self):
        (self.root/"MODELS.md").write_text("license")
        (self.root/"private").write_text("keep out")
        (self.root/"model-hashes.json").write_text(json.dumps({self.part.name:build_kit.digest(self.part)}))
        with patch.object(build_kit,"HERE",self.root):
            build_kit.add_weights(self.root, self.root/"out")
            self.assertEqual([f.name for f in (self.root/"out/offline/models").iterdir()], [self.part.name])
            self.assertEqual((self.root/"out/offline/MODELS.md").read_text(),"license")
            self.part.write_bytes(b"part-two")
            with self.assertRaises(ValueError):
                build_kit.add_weights(self.root, self.root/"out2")

    def test_public_supplement_only_contains_nine_named_weights(self):
        catalog = json.loads((build_kit.HERE/"model-hashes.json").read_text())
        self.assertEqual(len(catalog),9)
        self.assertEqual(catalog["upscaling/mangajanai/2x_IllustrationJaNai_V1_ESRGAN_120k.pth"],
                         "5f49a71d3cd0000a51ed0e3adfe5c11824740f1c58f7cb520d8d2d1e924c2b88")
        self.assertEqual(catalog["inpainting/lama_large_512px.ckpt"],
                         "11d30fbb3000fb2eceae318b75d9ced9229d99ae990a7f8b3ac35c8d31f2c935")
        for name, digest in catalog.items():
            self.assertRegex(name, r"^(inpainting/lama_large_512px\.ckpt|upscaling/mangajanai/2x_(MangaJaNai_\d+p_V1_ESRGAN_\d+k|IllustrationJaNai_V1_ESRGAN_120k)\.pth)$")
            self.assertRegex(digest, r"^[a-f0-9]{64}$")
