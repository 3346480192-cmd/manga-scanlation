import base64
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scanlation_helper as helper


class TrailingEllipsisTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.image = Path(directory.name) / "001.png"
        self.raw = Image.new("RGB",(220,250),"white")
        draw = ImageDraw.Draw(self.raw)
        self.dots = [(75,51+12*i,80,56+12*i) for i in range(6)]
        for box in self.dots:
            draw.ellipse(box, fill="black")
        self.raw.save(self.image)
        self.region = {"lines":[[[103,46],[144,46],[144,170],[103,170]]],
                       "texts":["魔王様"],"translation":"魔王大人︙","direction":"v","font_size":42}
        self.mask = Image.new("L", self.raw.size)
        ImageDraw.Draw(self.mask).rectangle((103,46,144,170),fill=255)
        self.cache = self.image.parent / "manga_translator_work/inpainted/001_inpainted.png"
        self.cache.parent.mkdir(parents=True)
        self.cache.write_bytes(b"old clean")
        self.save_project()

    def save_project(self,extra=()):
        encoded=io.BytesIO()
        self.mask.save(encoded,format="PNG")
        helper.atomic_json(helper.project(self.image),{"regions":[self.region,*extra],
            "mask_raw":base64.b64encode(encoded.getvalue()).decode()})

    def apply(self, mark=True, **flags):
        pack=helper.pack([self.image])
        r=pack["pages"][0]["regions"][0]
        if mark:
            r["clean_trailing_ellipsis"]=True
        r.update(flags)
        result=helper.apply(pack)
        encoded=helper.read_json(helper.project(self.image))["mask_raw"]
        return result, Image.open(io.BytesIO(base64.b64decode(encoded))).convert("L")

    def test_only_confirmed_dots_extend_mask_and_second_application_reuses_clean(self):
        _, unchanged=self.apply(mark=False)
        self.assertEqual(unchanged.tobytes(),self.mask.tobytes())
        result, mask=self.apply()
        self.assertEqual(len(result["ellipsis_cleanup"][0]["boxes"]),6)
        self.assertEqual(mask.getpixel((78,53)),255)
        strip = result["ellipsis_cleanup"][0]["strip"]
        self.assertEqual(mask.getpixel((strip[0]-1,60)),0)
        self.assertFalse(self.cache.exists())
        self.cache.write_bytes(b"verified clean")
        result, again=self.apply()
        self.assertEqual(result["ellipsis_cleanup"][0]["status"],"covered")
        self.assertEqual(again.tobytes(),mask.tobytes())
        self.assertEqual(self.cache.read_bytes(),b"verified clean")

    def test_keep_original_restores_the_exact_preexisting_local_mask(self):
        self.mask.putpixel((76,51),180)
        self.save_project()
        _,changed=self.apply()
        self.assertEqual(changed.getpixel((76,51)),255)
        _,restored=self.apply(mark=False,action="keep_original")
        self.assertEqual(restored.getpixel((76,51)),180)
        self.assertEqual(restored.getpixel((78,54)),0)

    def test_antialiased_edge_requires_recleaning_and_independent_art_is_protected(self):
        for x,y,right,bottom in self.dots:
            self.raw.putpixel((x+2,y-1),(185,185,185))
            ImageDraw.Draw(self.mask).ellipse((x,y,right,bottom),fill=255)
        self.raw.save(self.image)
        self.save_project()
        result,mask=self.apply()
        self.assertEqual(result["ellipsis_cleanup"][0]["status"],"cleaned")
        self.assertEqual(mask.getpixel((77,50)),255)
        self.raw.putpixel((73,49),(0,0,0))
        self.raw.save(self.image)
        self.save_project()
        result,mask=self.apply()
        self.assertEqual(result["ellipsis_cleanup"][0]["status"],"review")
        self.assertEqual(mask.getpixel((73,49)),0)

    def test_partial_edits_use_effective_translation_and_corridor_protects_other_text(self):
        p=helper.pack([self.image])
        p["pages"][0]["regions"]=[{"region_id":0,"clean_trailing_ellipsis":True}]
        self.assertEqual(helper.apply(p)["ellipsis_cleanup"][0]["status"],"cleaned")
        self.save_project([dict(self.region,lines=[[[86,68],[95,68],[95,73],[86,73]]])])
        result,_=self.apply()
        self.assertEqual(result["ellipsis_cleanup"][0]["status"],"review")

    def test_last_ocr_column_supplies_its_own_vertical_anchor(self):
        self.region["lines"]=[[[150,15],[192,15],[192,140],[150,140]], self.region["lines"][0]]
        self.save_project()
        result,_=self.apply()
        self.assertEqual(result["ellipsis_cleanup"][0]["status"],"cleaned")

    def test_dots_in_neighboring_bubble_and_protected_text_are_preserved(self):
        draw=ImageDraw.Draw(self.raw)
        draw.line((90,0,90,249),fill="black",width=2)
        self.raw.save(self.image)
        result,mask=self.apply()
        self.assertEqual(result["ellipsis_cleanup"][0]["status"],"review")
        self.assertEqual(mask.tobytes(),self.mask.tobytes())
        draw.line((90,0,90,249),fill="white",width=2)
        self.raw.save(self.image)
        other=dict(self.region,lines=[[[72,46],[84,46],[84,120],[72,120]]])
        self.save_project([other])
        _,mask=self.apply()
        self.assertEqual(mask.tobytes(),self.mask.tobytes())

    def test_textured_background_and_incomplete_column_require_visual_review(self):
        ImageDraw.Draw(self.raw).rectangle((64,37,100,136), fill=(222,222,222))
        for box in self.dots:
            ImageDraw.Draw(self.raw).ellipse(box,fill="black")
        for textured in (True,False):
            with self.subTest(textured=textured):
                if not textured:
                    self.raw.paste("white",(64,37,100,136))
                    for box in self.dots[:5]:
                        ImageDraw.Draw(self.raw).ellipse(box,fill="black")
                self.raw.save(self.image)
                result,mask=self.apply()
                self.assertEqual(result["ellipsis_cleanup"][0]["status"],"review")
                self.assertEqual(mask.tobytes(),self.mask.tobytes())

    def test_pack_digest_and_qc_use_one_persisted_project_read(self):
        project=helper.project(self.image)
        expected_digest=helper.digest(project)
        expected_qc=helper.validate(helper.read_json(project))
        reads=[]
        read=Path.read_bytes
        def counted(path):
            reads.append(path)
            return read(path)
        reports={}
        with patch.object(Path,"read_bytes",counted):
            pack=helper.pack([self.image],qc_reports=reports)
        self.assertEqual(reads,[project])
        self.assertEqual(pack["pages"][0]["source_sha256"],expected_digest)
        self.assertEqual(reports[str(self.image)],expected_qc)
