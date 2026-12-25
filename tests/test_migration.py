import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import migration_check as smoke
import scanlation_runtime as runtime
import scanlation_helper as helper


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="换机 test ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.project = self.base / "引擎 稳定"
        self.skill = self.base / "技能 v1"
        self.skill.mkdir()
        self.config = self.skill / "runtime.local.json"
        self.config.write_text(json.dumps(dict(schema=1, cpu=True, engine=str(self.project))), encoding="utf-8-sig")

    def test_priority_and_spaces(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(runtime.engine_root(skill=self.skill), self.project.resolve())
            os.environ["SCANLATION_ENGINE"] = str(self.base)
            self.assertEqual(runtime.engine_root(skill=self.skill), self.base.resolve())
            self.assertEqual(runtime.engine_root(self.project, self.skill), self.project.resolve())

    def test_missing_and_bad_binding(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(runtime.binding(self.base), {})
            for invalid in ("{}", "bad json", '{"schema":1,"cpu":false,"engine":"../fake"}'):
                self.config.write_text(invalid)
                with self.assertRaises(ValueError):
                    runtime.engine_root(skill=self.skill)

    def test_relative_engine_is_not_resolved_from_task(self):
        with self.assertRaises(ValueError):
            runtime.engine_root("relative-engine")

    def test_powershell_and_runtime_layouts_agree(self):
        text = (SCRIPTS / "runtime.ps1").read_text(encoding="utf8")
        positions = [text.index("'" + name + "'") for name in runtime.PYTHONS]
        self.assertEqual(positions, sorted(positions))

    def test_portable_and_source_interpreters(self):
        for name in ("packaging/python/python.exe", ".venv/Scripts/python.exe"):
            selected = self.project/name
            selected.parent.mkdir(parents=True)
            selected.touch()
            self.assertEqual(runtime.interpreter(self.project), selected)

    def test_cpu_policy_and_override(self):
        with patch.dict(os.environ, {"SCANLATION_CPU":"1"}):
            configs = helper.prepare(self.base/"a")
            self.assertTrue(all(not config["cli"]["use_gpu"] for config in configs.values()))
            self.assertTrue(helper.prepare(self.base/"b", no_gpu=False)["extract_raw"]["cli"]["use_gpu"])

    def test_absent_engine_does_not_pass_strict_check(self):
        for flag, expected in (([], 0), (["--require-ready"], 1)):
            result = subprocess.run([sys.executable,"-B","-X","utf8",str(SCRIPTS/"scanlation_helper.py"),
                                     "preflight","--repo-root",str(self.project),*flag],capture_output=True)
            self.assertEqual(result.returncode, expected, result.stderr)
            report = json.loads(result.stdout)
            self.assertFalse(report["readiness"]["ready"])
            self.assertIn("engine_python_missing", report["readiness"]["errors"])
            self.assertFalse(self.project.exists())

    def test_model_size_and_load_boundary(self):
        files = [dict(path=name,bytes=1) for name in
                 ("detect-20241225.ckpt", "ocr_ar_48px.ckpt", "lama_large_512px.ckpt")]
        info = dict(gpu=dict(cuda=False),python_exists=True,result_writable=True,model_files=files)
        self.assertTrue(runtime.readiness(info,True)["ready"])
        self.assertFalse(runtime.readiness(info,True)["verified_inference"])
        self.assertFalse(runtime.readiness(info,False)["ready"])
        files[0]["bytes"]=0
        self.assertIn("detection",runtime.readiness(info,True)["missing_models"])
        info["gpu"]["dependency_errors"] = {"cv2":"missing"}
        self.assertIn("python_dependencies",runtime.readiness(info,True)["errors"])

    def test_missing_font_and_bad_file(self):
        (self.base/"ChillRoundGothic_Medium.ttf").write_bytes(b"bad")
        result=runtime.font_report("你好", [self.base])
        self.assertIn("ChillRoundGothic_Medium.ttf",result["unusable"])
        self.assertIn("Yozai-Medium.ttf",result["missing"])
        self.assertEqual(result["roles"]["dialogue"],[])

    def test_controlled_font_coverage(self):
        name="LXGWMarkerGothic-Regular.ttf"
        (self.base/name).touch()
        with patch("PIL.ImageFont.truetype"), patch("fontTools.ttLib.TTFont") as face:
            face.return_value.__enter__.return_value.getBestCmap.return_value = {ord("春"):"a"}
            result = runtime.font_report("春[BR]雨", [self.base])
            self.assertEqual(result["missing_glyphs"][name],"雨")
            self.assertEqual(result["roles"]["dialogue"], [])
            self.assertEqual(len(runtime.font_report("春", [self.base])["roles"]["dialogue"]),1)

    def test_blank_or_unerased_smoke_output_fails(self):
        src, clean, final = [self.base/n for n in ("src.png","bg.png","final.png")]
        image = Image.new("RGB",(1200,1650),"white")
        image.save(clean)
        ImageDraw.Draw(image).rectangle((857,321,895,401),fill="black")
        image.save(src)
        with self.assertRaises(ValueError):
            smoke.check_pixels(src,src,src)
        with self.assertRaises(ValueError):
            smoke.check_pixels(src,clean,clean)
        ImageDraw.Draw(image).rectangle((100,200,180,260),fill="black")
        image.save(final)
        with self.assertRaises(ValueError):
            smoke.check_pixels(src,clean,final)

    def test_never_reuses_an_existing_smoke_directory(self):
        with patch.object(sys,"argv",["smoke","--out",str(self.base)]):
            with self.assertRaises(FileExistsError):
                smoke.main()

    def test_two_real_upscale_outputs_are_required(self):
        p = self.base/"large"
        p.mkdir()
        image = Image.new("RGB", (640,880), "white")
        ImageDraw.Draw(image).rectangle((250,300,350,400),fill="black")
        image.save(p/"001.png")
        with self.assertRaisesRegex(ValueError, "002.png"):
            smoke.check_upscale_output(p)
        image.save(p/"002.png")
        with self.assertRaisesRegex(ValueError, "Color"):
            smoke.check_upscale_output(p)
        ImageDraw.Draw(image).rectangle((31,42,57,61),fill="blue")
        image.save(p/"002.png")
        self.assertEqual(len(smoke.check_upscale_output(p)), 2)
        image.resize((320,440)).save(p/"002.png")
        with self.assertRaisesRegex(ValueError, "2x"):
            smoke.check_upscale_output(p)
        Image.new("RGB", (640,880), "white").save(p/"002.png")
        with self.assertRaisesRegex(ValueError, "blank"):
            smoke.check_upscale_output(p)
        (p/"additional").mkdir()
        image.save(p/"additional/001.png")
        with self.assertRaisesRegex(ValueError, "found 2"):
            smoke.check_upscale_output(p)
