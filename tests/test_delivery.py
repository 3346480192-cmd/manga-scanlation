import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scanlation_helper as helper
import page_evidence as evidence


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.img = self.root / "raw/001.webp"
        self.img.parent.mkdir()
        self.img.write_bytes(b"source")
        self.output = self.root / "output"
        self.output.mkdir()
        self.png = self.output / "001.png"
        self.png.write_bytes(b"engine")
        self.config = self.root / "render.json"
        self.config.write_text("{}")
        self.quad = [[0,0],[8,0],[8,10],[0,10]]
        self.regions = [{"lines":[self.quad],"texts":["x"],"translation":text,"font_size":30}
                        for text in ["正文", "旁注"]]
        helper.atomic_json(helper.project(self.img), {"regions":self.regions})

    def test_geometry_rejects_equal_count_swap_and_old_formats(self):
        rows = [dict(r, dst_points=[self.quad]) for r in self.regions]
        data = dict(inputs=evidence.geometry_key(self.img,self.config), regions=rows)
        self.assertEqual(evidence.verified_boxes(data,self.img,self.config),rows)
        for wrong in [rows,dict(data,regions=rows[::-1])]:
            with self.assertRaises(ValueError):
                evidence.verified_boxes(wrong,self.img,self.config)
        helper.atomic_json(helper.project(self.img), {"regions":self.regions[::-1]})
        with self.assertRaises(ValueError):
            evidence.verified_boxes(data,self.img,self.config)

    def test_fit_dialogue_with_explicit_small_note(self):
        p=helper.pack([self.img])
        main,note=p["pages"][0]["regions"]
        main["translation"]="这是一句变长的普通对白。"
        note["font_size"]=16
        helper.apply(p,fit_dialogue=True)
        self.assertFalse(helper.read_json(helper.project(self.img))["skip_font_scaling"])
        p=helper.pack([self.img])
        helper.apply(p,keep_font_size=True)
        self.assertTrue(helper.read_json(helper.project(self.img))["skip_font_scaling"])

    def test_chapter_resume_after_interruption(self):
        def status():
            return evidence.next_stage(self.output,self.img)
        def record(stage,**kwargs):
            evidence.record_page(self.output,self.img,stage,png=self.png,**kwargs)
        self.assertEqual(status(),"verify_existing")
        record("rendered")
        self.assertEqual(status(),"visual_review")
        record("needs_review",rounds=2)
        self.assertEqual(status(),"report_issue")
        record("accepted",require_psd=True)
        self.assertEqual(status(),"export_psd")
        psd=self.output/"001.psd"
        psd.write_bytes(b"psd")
        record("accepted",require_psd=True,psd=psd)
        self.assertEqual(status(),"complete")
        self.assertFalse(helper.pack([self.img],only_missing_output=self.output)["pages"])
        psd.unlink()
        self.assertEqual(status(),"export_psd")
        helper.atomic_json(helper.project(self.img),{"regions":[]})
        self.assertEqual(status(),"qc_and_render")
        self.img.write_bytes(b"changed")
        self.assertEqual(status(),"extract")
        self.png.write_bytes(b"changed")
        record("preserved")
        self.assertEqual(status(),"complete")
