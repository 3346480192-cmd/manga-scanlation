import base64
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from scanlation_helper import prepare


# Run in a child because the launcher installs a process-wide audit hook.
PROBE = """
import json
import os
import runpy
import sys
from types import ModuleType
from unittest.mock import patch

launcher, config, *checks = sys.argv[1:]
lines = [[[444, 670], [483, 670], [483, 742], [444, 742]]]

class TextBlock:
    def __init__(self, lines, center=None):
        self.lines = lines
        self._center_override = center

    def to_dict(self):
        return {"lines": self.lines, "center": [463.5, 706.0], "angle": 12}

def engine_anchor(*, apply_bubble_centering, skip_font_scaling=False):
    if skip_font_scaling:
        return "center_box"
    return "center" if apply_bubble_centering else "top"

def run_engine(*args, **kwargs):
    if checks == ["anchors"]:
        print(json.dumps([
            rendering._resolve_layout_anchor_mode(apply_bubble_centering=by_mask, skip_font_scaling=locked)
            for locked, by_mask in ((False, False), (False, True), (True, False), (True, True))
        ]))
        return
    edited = TextBlock(lines, center=[470, 709])
    first = edited.to_dict()
    second = TextBlock(first["lines"], first["center"]).to_dict()
    print(json.dumps([TextBlock(lines).to_dict(), first, second]))

utils = ModuleType("manga_translator.utils")
utils.TextBlock = TextBlock
engine = ModuleType("manga_translator")
rendering = ModuleType("manga_translator.rendering")
rendering._resolve_layout_anchor_mode = engine_anchor
engine.rendering = rendering
modules = {"manga_translator": engine, "manga_translator.rendering": rendering,
           "manga_translator.utils": utils, "dotenv": ModuleType("dotenv")}
sys.argv = [launcher, "local", "--config", config]
with patch.dict(sys.modules, modules), patch.object(os, "chdir"), patch.object(runpy, "run_module", run_engine):
    runpy.run_path(launcher, run_name="__main__")
"""


class GuardedLauncherTests(unittest.TestCase):
    def test_only_reviewed_render_centers_the_unlocked_default_anchor(self):
        with tempfile.TemporaryDirectory() as temporary:
            configs = Path(temporary) / "configs"
            prepare(configs)
            for name, default in (("extract_raw", "top"), ("render_from_json", "center_box")):
                with self.subTest(config=name):
                    result = subprocess.run(
                        [sys.executable, "-B", "-X", "utf8", "-I", "-c", PROBE,
                         str(SCRIPTS / "run_local_guarded.py"), str(configs / (name + ".json")), "anchors"],
                        capture_output=True, text=True, encoding="utf-8", check=True,
                    )
                    self.assertEqual(json.loads(result.stdout), [default, "center", "center_box", "center_box"])

    def test_serialization_retains_explicit_center_across_two_writebacks(self):
        with tempfile.TemporaryDirectory() as temporary:
            configs = Path(temporary) / "configs"
            prepare(configs)
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "-I", "-c", PROBE,
                 str(SCRIPTS / "run_local_guarded.py"), str(configs / "extract_raw.json")],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
        untouched, first, second = json.loads(result.stdout)
        self.assertEqual(untouched["center"], [463.5, 706.0])
        expected = {**untouched, "center": [470.0, 709.0]}
        self.assertEqual(first, expected)
        self.assertEqual(second, expected)


# Only the engine and its install location are substitutes. The recursive
# command runs the same launcher, audit hook and geometry checks as its parent.
STUB_ENGINE = """
import json
import shutil
import sys
import time
from pathlib import Path
from .utils import TextBlock

assert sys.flags.isolated and sys.flags.utf8_mode
if '-h' in sys.argv or '--help' in sys.argv:
    print('stub help')
    sys.exit(0)
if '--version' in sys.argv:
    print('stub version')
    sys.exit(0)
assert sys.argv[1] == 'local'
task = Path(sys.argv[sys.argv.index('--config') + 1]).parents[1]
start = time.monotonic()
(task / 'entered').touch()
while (task / 'hold').exists():
    if time.monotonic() - start > 30:
        raise TimeoutError('test controller did not release engine')
    time.sleep(0.025)
if '-i' in sys.argv:
    import numpy as np
    image = Path(sys.argv[sys.argv.index('-i') + 1])
    output = Path(sys.argv[sys.argv.index('-o') + 1])
    project = image.parent / 'manga_translator_work/json' / (image.stem + '_translations.json')
    for region in json.loads(project.read_text())['regions']:
        block = TextBlock(**region)
        block.lines = np.array(block.lines)
        block.dst_points = block.lines.copy()
    shutil.copyfile(image, output / image.name)
(task / 'interval.json').write_text(json.dumps([start, time.monotonic()]))
"""


class GpuLockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "engine"
        scripts = self.root / "scripts"
        scripts.mkdir()
        self.launcher = scripts / "run_local_guarded.py"
        (self.root / "runtime.local.json").write_text(json.dumps(
            {"schema": 1, "engine": str(self.repo), "cpu": False}), encoding="utf-8")
        for name in ("page_evidence.py", "scanlation_helper.py", "scanlation_runtime.py", self.launcher.name):
            shutil.copyfile(SCRIPTS / name, scripts / name)
        (scripts / "dotenv.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "(Path(sys.argv[sys.argv.index('--config') + 1]).parents[1] / 'boot').touch()\n"
        )
        package = self.repo / "manga_translator"
        utils = package / "utils"
        utils.mkdir(parents=True)
        (package / "__main__.py").write_text(STUB_ENGINE)
        (package / "__init__.py").write_text("class MangaTranslator: pass\n")
        (package / "rendering.py").write_text("def _resolve_layout_anchor_mode(**kwargs): return 'top'\n")
        (package / "config.py").write_text(
            "class Config:\n    @staticmethod\n    def model_json_schema(): return {'psd': True}\n"
        )
        (utils / "__init__.py").write_text(
            "class Context:\n    def __init__(self, **fields): self.__dict__.update(fields)\n"
            "class TextBlock:\n"
            "    def __init__(self, lines, translation='', font_size=10, **kwargs):\n"
            "        self.lines, self.translation, self.font_size = lines, translation, font_size\n"
            "    def to_dict(self): return vars(self).copy()\n"
        )
        (utils / "photoshop_export.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "def get_psd_output_path(image): return image + '.stub-psd'\n"
            "def photoshop_export(target, ctx, **kwargs):\n"
            "    Path(target).write_text(json.dumps([r.dst_points.tolist() for r in ctx.text_regions]))\n"
            "    return target\n"
        )

    def launch(self, name, *args, render=False, lock="shared.lock"):
        configs = self.root / name / "configs"
        prepare(configs)
        config = configs / ("render_from_json.json" if render else "extract_raw.json")
        env = os.environ.copy()
        env.pop("SCANLATION_ENGINE", None)
        if lock is None:
            env.pop("SCANLATION_GPU_LOCK", None)
            env.update(TMPDIR=str(self.root), TEMP=str(self.root), TMP=str(self.root))
        else:
            env["SCANLATION_GPU_LOCK"] = str(lock)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", "-I", str(self.launcher), *map(str, args), "--config", str(config)],
            env=env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
            start_new_session=os.name != "nt",
        )
        self.addCleanup(self.stop, proc)
        return proc

    @staticmethod
    def stop(proc):
        try:
            if proc.poll() is None:
                if os.name == "nt":
                    # A timed-out exporter may have a child blocked on its lock.
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True, check=True, timeout=10)
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=10)
        finally:
            proc.stdout.close()

    def finish(self, proc, timeout=8):
        output, _ = proc.communicate(timeout=timeout)
        self.assertEqual(proc.returncode, 0, output)
        return output

    def wait_for_file(self, proc, path):
        deadline = time.monotonic() + 8
        while not path.exists():
            if proc.poll() is not None:
                self.fail(f"Exited before {path.name}: {proc.communicate(timeout=1)[0]}")
            self.assertLess(time.monotonic(), deadline, f"Timed out waiting for {path.name}")
            time.sleep(0.025)

    def holder(self):
        task = self.root / "first"
        task.mkdir()
        (task / "hold").touch()
        proc = self.launch("first", "local")
        self.wait_for_file(proc, task / "entered")
        return proc

    def events(self, name):
        log = self.root / name / "evidence/guard.jsonl"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def test_local_engines_serialize_and_time_only_the_run_after_acquisition(self):
        lock = self.root / "shared.lock"
        lock.write_bytes(b"keep existing lock contents")
        first = self.holder()
        acquired_before_second = [e["event"] for e in self.events("first")]
        second = self.launch("second", "local", render=True)
        self.wait_for_file(second, self.root / "second/boot")
        # Leave the first inside the engine until the isolated contender has started.
        with self.assertRaises(subprocess.TimeoutExpired, msg="second engine finished while first was held"):
            second.wait(timeout=0.6)
        (self.root / "first/hold").unlink()
        self.finish(first)
        self.finish(second)
        first_start, first_end = json.loads((self.root / "first/interval.json").read_text())
        second_start, second_end = json.loads((self.root / "second/interval.json").read_text())
        self.assertLessEqual(first_start, first_end)
        self.assertLessEqual(first_end, second_start)
        self.assertLessEqual(second_start, second_end)
        self.assertIn("gpu_lock_wait_seconds", acquired_before_second)
        events = self.events("second")
        self.assertEqual([e["event"] for e in events], ["gpu_lock_wait_seconds", "start", "elapsed_seconds"])
        self.assertGreater(events[0]["detail"], 0)
        self.assertEqual(lock.read_bytes(), b"keep existing lock contents")

    def test_help_descriptions_and_nonlocal_command_finish_while_gpu_is_held(self):
        first = self.holder()
        cases = [(("local", "--help"), "stub help"), (("local", "-h"), "stub help"),
                 (("--describe-config",), "/psd"), (("--describe-export",), "TextBlock"),
                 (("local", "--describe-config"), "/psd"), (("local", "--describe-export"), "TextBlock"),
                 (("--version",), "stub version")]
        for idx, (args, expected) in enumerate(cases):
            with self.subTest(args=args):
                name = f"skip-{idx}"
                self.assertIn(expected, self.finish(self.launch(name, *args), timeout=3))
                self.assertNotIn("gpu_lock_wait_seconds", [e["event"] for e in self.events(name)])
        self.assertIsNone(first.poll())
        self.assertIn("gpu_lock_wait_seconds", [e["event"] for e in self.events("first")])
        first.kill()
        first.wait(timeout=5)
        self.finish(self.launch("after-kill", "local"))

    def make_export_page(self):
        image = self.root / "page.png"
        Image.new("RGB", (12, 12), "white").save(image)
        work = self.root / "manga_translator_work"
        (work / "inpainted").mkdir(parents=True)
        shutil.copyfile(image, work / "inpainted/page_inpainted.png")
        (work / "json").mkdir()
        lines = [[[1, 2], [8, 2], [8, 9], [1, 9]]]
        project = {"regions": [{"lines": lines, "translation": "A", "font_size": 10}],
                   "mask_raw": base64.b64encode(image.read_bytes()).decode("ascii")}
        (work / "json/page_translations.json").write_text(json.dumps(project))
        return image, lines

    def test_missing_geometry_runs_a_locked_child_then_exports_verified_boxes(self):
        image, lines = self.make_export_page()
        output = self.finish(self.launch("export", "--export-existing", image, render=True))
        self.assertIn("PSD_EXPORT", output)
        self.assertEqual(json.loads(Path(str(image) + ".stub-psd").read_text()), [lines])
        evidence = self.root / "export/evidence/page-render-geometry.json"
        self.assertEqual(json.loads(evidence.read_text())["regions"][0]["dst_points"], lines)
        self.assertEqual([e["event"] for e in self.events("export")],
                         ["gpu_lock_wait_seconds", "start", "elapsed_seconds", "psd_export"])
        self.assertTrue((self.root / "shared.lock").is_file())

    def test_skipped_commands_validate_override_without_creating_a_lock(self):
        image, _ = self.make_export_page()
        # Populate valid geometry so the outer export can succeed on its own.
        self.finish(self.launch("cached", "--export-existing", image, render=True))
        cases = [("local", "-h"), ("local", "--help"), ("--describe-config",),
                 ("--describe-export",), ("--version",), ("--export-existing", image)]
        for args in cases:
            with self.subTest(args=args):
                safe = self.root / "unused.lock"
                self.finish(self.launch("cached", *args, render=True, lock=safe))
                self.assertFalse(safe.exists())
                denied = self.repo / "result" / "denied.lock"
                denied.parent.mkdir(exist_ok=True)
                proc = self.launch("cached", *args, render=True, lock=denied.relative_to(self.root))
                output, _ = proc.communicate(timeout=5)
                self.assertNotEqual(proc.returncode, 0, output)
                self.assertIn("lock", output.lower())
                self.assertFalse(denied.exists())
        self.assertEqual([e["event"] for e in self.events("cached")].count("gpu_lock_wait_seconds"), 1)

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_extended_path_to_engine_is_refused(self):
        parent = self.repo / "models"
        parent.mkdir()
        lock = parent / "denied.lock"
        extended = "\\\\?\\" + str(lock)
        proc = self.launch("extended", "local", lock=extended)
        output, _ = proc.communicate(timeout=5)
        self.assertNotEqual(proc.returncode, 0, output)
        self.assertFalse(lock.exists())
        self.assertIn("lock", output.lower())

    def test_overrides_inside_engine_including_generated_directories_are_refused(self):
        for directory in ("", "models", "result"):
            with self.subTest(directory=directory):
                parent = self.repo / directory
                parent.mkdir(exist_ok=True)
                lock = parent / "denied.lock"
                proc = self.launch("unsafe", "local", lock=lock.relative_to(self.root))
                output, _ = proc.communicate(timeout=5)
                self.assertNotEqual(proc.returncode, 0, output)
                self.assertIn("lock", output.lower())
                self.assertFalse(lock.exists())
                self.assertFalse((self.root / "unsafe/entered").exists())

    def test_default_lock_is_in_system_temp(self):
        self.finish(self.launch("default", "local", lock=None))
        self.assertTrue((self.root / "manga-scanlation-gpu.lock").is_file())
