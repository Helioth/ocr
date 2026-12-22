"""Cache of PaddleOCR results (ocr_pipeline.PaddleCache), a tool of the bench.

It must give back exactly what PaddleOCR gave, for the same image bytes,
options, settings and versions only, and stay off unless OCR_PADDLE_CACHE
names a folder.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy  # noqa: E402
from PIL import Image  # noqa: E402

import ocr_pipeline  # noqa: E402
from fakes import fake_env, make_fake_tools  # noqa: E402

SETTINGS = ocr_pipeline.paddle_settings(4)


def paddle_page(png, turns=1, angle=90, spoil=False):
    """A PaddleOCR page result of the kind the tool reads, for ``png``:
    numpy types as PaddleOCR gives them, the image turned by the classifier."""
    with Image.open(png) as picture:
        pixels = numpy.asarray(picture.convert("RGB"))[:, :, ::-1]
    image = numpy.ascontiguousarray(numpy.rot90(pixels, turns))
    if spoil:
        image = image.copy()
        image[0, 0, 0] ^= 1  # not a turn of the input: kept whole
    boxes = numpy.array([[3, 4, 30, 12], [2, 15, 33, 25]], dtype=numpy.int16)
    return {"rec_texts": ["Le comité", "approuve 2 026 francs"],
            "rec_scores": [numpy.float32(0.98765), numpy.float32(0.61234)],
            "rec_boxes": boxes,
            "rec_polys": [numpy.array([[3, 4], [30, 4], [30, 12], [3, 12]], dtype=numpy.int16),
                          numpy.array([[2, 15], [33, 15], [33, 25], [2, 25]], dtype=numpy.int16)],
            "doc_preprocessor_res": {"angle": numpy.int64(angle), "output_img": image}}


class CacheTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.png = self.folder / "page-0001.png"
        rng = numpy.random.default_rng(3)
        Image.fromarray(rng.integers(0, 255, (30, 40, 3), dtype=numpy.uint8)).save(self.png)
        self.cache = ocr_pipeline.PaddleCache(self.folder / "cache", SETTINGS)

    def assert_same_reading(self, original, stored):
        self.assertEqual(ocr_pipeline.raw_result(original, self.png), ocr_pipeline.raw_result(stored, self.png))
        a = original["doc_preprocessor_res"]["output_img"]
        b = stored["doc_preprocessor_res"]["output_img"]
        self.assertEqual((a.dtype, a.shape), (b.dtype, b.shape))
        self.assertTrue(numpy.array_equal(a, b))
        self.assertEqual(ocr_pipeline.box_inks(original, self.png, ocr_pipeline.raw_result(original, self.png)),
                         ocr_pipeline.box_inks(stored, self.png, ocr_pipeline.raw_result(stored, self.png)))

    def test_the_result_comes_back_the_same(self):
        for turns, spoil in ((0, False), (1, False), (2, False), (3, False), (1, True)):
            with self.subTest(turns=turns, spoil=spoil):
                original = paddle_page(self.png, turns, angle=90 * turns, spoil=spoil)
                options = {"use_doc_orientation_classify": False} if turns == 0 else {}
                self.cache.store(str(self.png), options, [original])
                stored = self.cache.load(str(self.png), options)
                self.assertEqual(len(stored), 1)
                self.assert_same_reading(original, stored[0])
                with numpy.load(self.cache._file(str(self.png), options)) as data:
                    # a turn of the input image is kept as the turn, another image whole
                    self.assertEqual(any(name.endswith(".image") for name in data.files), spoil)

    def test_empty_results_and_images_without_pixels(self):
        self.cache.store(str(self.png), {}, [])
        self.assertEqual(self.cache.load(str(self.png), {}), [])
        page = {"rec_texts": [], "rec_scores": [], "rec_boxes": [], "rec_polys": [],
                "doc_preprocessor_res": {"angle": 0, "output_img": ocr_pipeline._ImageShape((30, 40, 3))}}
        self.cache.store(str(self.png), {"x": 1}, [page])
        stored = self.cache.load(str(self.png), {"x": 1})[0]
        self.assertEqual(ocr_pipeline.raw_result(stored, self.png), ocr_pipeline.raw_result(page, self.png))

    def test_anything_that_changes_the_reading_changes_the_key(self):
        self.cache.store(str(self.png), {}, [paddle_page(self.png)])
        self.assertIsNotNone(self.cache.load(str(self.png), {}))
        self.assertIsNone(self.cache.load(str(self.png), {"use_doc_orientation_classify": False}))
        other_settings = ocr_pipeline.PaddleCache(self.folder / "cache", dict(SETTINGS, text_det_thresh=0.3))
        self.assertIsNone(other_settings.load(str(self.png), {}))
        other_threads = ocr_pipeline.PaddleCache(self.folder / "cache", ocr_pipeline.paddle_settings(2))
        self.assertIsNone(other_threads.load(str(self.png), {}))
        with mock.patch("importlib.metadata.version", lambda name: "9.9"):
            other_versions = ocr_pipeline.PaddleCache(self.folder / "cache", SETTINGS)
        self.assertIsNone(other_versions.load(str(self.png), {}))
        with Image.open(self.png) as picture:  # one pixel changed: another image
            pixels = numpy.asarray(picture).copy()
        pixels[5, 5, 1] ^= 1
        Image.fromarray(pixels).save(self.png)
        self.assertIsNone(self.cache.load(str(self.png), {}))

    def test_a_damaged_entry_is_read_again(self):
        self.cache.store(str(self.png), {}, [paddle_page(self.png)])
        self.cache._file(str(self.png), {}).write_bytes(b"not a zip")
        self.assertIsNone(self.cache.load(str(self.png), {}))

    def test_the_engine_is_loaded_only_for_an_image_not_in_the_cache(self):
        calls = []

        class FakeOCR:
            def predict(self, path, **options):
                calls.append((path, options))
                return [paddle_page(Path(path), turns=2, angle=180)]

        report = mock.Mock()
        with mock.patch.dict(os.environ, {ocr_pipeline.PADDLE_CACHE_VARIABLE: str(self.folder / "cache")}), \
                mock.patch.object(ocr_pipeline, "load_paddle", lambda *args, **kwargs: FakeOCR()), \
                contextlib.redirect_stderr(io.StringIO()):
            first = ocr_pipeline.Engine(4).recognise(self.png, report)
            self.assertEqual(len(calls), 2)  # a short reading turned by 180° is read again upright
            with mock.patch.object(ocr_pipeline, "load_paddle", mock.Mock(side_effect=AssertionError("loaded"))):
                engine = ocr_pipeline.Engine(4)
                second = engine.recognise(self.png, report)
        self.assertEqual(len(calls), 2)
        self.assertEqual(first, second)
        self.assertEqual((engine.cache.hits, engine.cache.misses), (2, 0))
        self.assertIsNone(engine.ocr)
        logged = [c.args[0] for c in report.log.call_args_list]
        self.assertEqual(logged, ["Initialisation de PaddleOCR…"] * 2)  # the same messages as without the cache

    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ocr_pipeline.PADDLE_CACHE_VARIABLE, None)
            self.assertIsNone(ocr_pipeline.Engine(4).cache)


class CachedPipelineTest(unittest.TestCase):
    def test_a_second_run_reads_nothing_again_and_delivers_the_same(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            bin_dir, modules = make_fake_tools(folder / "fake", sys.executable)
            pdf = folder / "doc.pdf"
            pdf.write_bytes(b"%PDF-1.4 fake")
            log = folder / "predict.log"
            pages = [["Procès-verbal", "Le comité approuve les comptes.", "1"], ["Suite du texte.", "2"]]
            outputs = []
            for run, cache in (("a", True), ("b", True), ("c", False)):
                extra = {ocr_pipeline.PADDLE_CACHE_VARIABLE: folder / "paddle"} if cache else {}
                environment = fake_env(bin_dir, modules, folder / "cache", None, FAKE_PAGES=len(pages),
                                       FAKE_PAGE_TEXTS=json.dumps(pages), FAKE_PREDICT_LOG=log, **extra)
                output = folder / f"{run}.txt"
                done = subprocess.run([sys.executable, str(ROOT / "ocr_pipeline.py"), str(pdf), "--json", "--no-llm",
                                       "--output", str(output)], env=environment, cwd=ROOT, capture_output=True,
                                      timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr.decode())
                outputs.append(output.read_bytes())
                logs = [json.loads(line)["message"] for line in done.stdout.decode().splitlines()
                        if json.loads(line)["type"] == "log"]
                outputs.append([m for m in logs if not m.startswith(("Résultat", "Page "))])
                outputs.append(len(log.read_text().splitlines()))
            self.assertEqual(outputs[0], outputs[3])
            self.assertEqual(outputs[0], outputs[6])
            self.assertEqual(outputs[1], outputs[4])
            self.assertEqual((outputs[2], outputs[5], outputs[8]), (2, 2, 4))  # run b read nothing, c (no cache) did


if __name__ == "__main__":
    unittest.main()
