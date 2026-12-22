"""Cache of PaddleOCR results (ocr_pipeline.PaddleCache), a tool of the bench.

It must give back exactly what PaddleOCR gave, for the same image bytes,
options, settings, versions and model files only, and stay off unless
OCR_PADDLE_CACHE names a folder; what it served is said (paddle_cache),
so that its seconds are not taken for a speed.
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

    def test_model_files_and_kept_fields_are_in_the_key(self):
        models = self.folder / "pdx" / "official_models" / "PP-Fake_rec"
        models.mkdir(parents=True)
        (models / "inference.pdiparams").write_bytes(b"1234")
        with mock.patch.dict(os.environ, {"PADDLE_PDX_CACHE_HOME": str(self.folder / "pdx")}):
            ocr_pipeline.PaddleCache(self.folder / "cache", SETTINGS).store(str(self.png), {}, [paddle_page(self.png)])
            (models / ".cache").mkdir()
            (models / ".cache" / "inference.pdiparams.lock").write_text("")  # a download note: same models
            self.assertIsNotNone(ocr_pipeline.PaddleCache(self.folder / "cache", SETTINGS).load(str(self.png), {}))
            with mock.patch.object(ocr_pipeline, "PADDLE_RESULT_FIELDS", ocr_pipeline.PADDLE_RESULT_FIELDS + ("x",)):
                self.assertIsNone(ocr_pipeline.PaddleCache(self.folder / "cache", SETTINGS).load(str(self.png), {}))
            (models / "inference.pdiparams").write_bytes(b"12345")  # the model replaced
            self.assertIsNone(ocr_pipeline.PaddleCache(self.folder / "cache", SETTINGS).load(str(self.png), {}))

    def test_a_restored_result_refuses_a_field_it_does_not_keep(self):
        self.cache.store(str(self.png), {}, [paddle_page(self.png)])
        page = self.cache.load(str(self.png), {})[0]
        self.assertEqual(page["rec_texts"], ["Le comité", "approuve 2 026 francs"])
        self.assertEqual(int(page["doc_preprocessor_res"].get("angle")), 90)
        for read in (lambda: page.get("dt_polys"), lambda: page["textline_orientation_angles"],
                     lambda: "dt_polys" in page, lambda: page["doc_preprocessor_res"].get("rot_img")):
            with self.assertRaises(ocr_pipeline.PaddleCacheFieldError):
                read()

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
            outputs, served = [], []
            for run, cache in (("a", True), ("b", True), ("c", False)):
                extra = {ocr_pipeline.PADDLE_CACHE_VARIABLE: folder / "paddle"} if cache else {}
                environment = fake_env(bin_dir, modules, folder / "cache", None, FAKE_PAGES=len(pages),
                                       FAKE_PAGE_TEXTS=json.dumps(pages), FAKE_PREDICT_LOG=log, **extra)
                output = folder / f"{run}.txt"
                done = subprocess.run([sys.executable, str(ROOT / "ocr_pipeline.py"), str(pdf), "--json", "--no-llm",
                                       "--output", str(output), "--raw-dir", str(folder / f"raw-{run}")],
                                      env=environment, cwd=ROOT, capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr.decode())
                outputs.append(output.read_bytes())
                events = [json.loads(line) for line in done.stdout.decode().splitlines()]
                raw = json.loads((folder / f"raw-{run}" / "doc" / "page-1.json").read_text(encoding="utf-8"))
                served.append((next(e for e in events if e["type"] == "done").get("paddle_cache"),
                               raw.get("paddle_cache")))
                logs = [e["message"] for e in events if e["type"] == "log"]
                outputs.append([m for m in logs if not m.startswith(("Résultat", "Page "))])
                outputs.append(len(log.read_text().splitlines()))
            self.assertEqual(outputs[0], outputs[3])
            self.assertEqual(outputs[0], outputs[6])
            self.assertEqual(outputs[1], outputs[4])
            self.assertEqual((outputs[2], outputs[5], outputs[8]), (2, 2, 4))  # run b read nothing, c (no cache) did
            # what the cache served, for the document and for page 1: said only when it is on
            self.assertEqual(served, [({"hits": 0, "misses": 2}, {"hits": 0, "misses": 1}),
                                      ({"hits": 2, "misses": 0}, {"hits": 1, "misses": 0}), (None, None)])


class BenchCacheMarkTest(unittest.TestCase):
    """bench/score.py: the seconds of readings served by the cache are no speed."""

    def test_cached_readings_show_cache_instead_of_seconds(self):
        sys.path.insert(0, str(ROOT / "bench"))
        import score
        scores = dict.fromkeys(("CER", "WER", "BoW_F1", "order", "brk_recall", "brk_prec", "footers_left",
                                "hyphens_kept"), 0)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, run in (("A_x_moyen", {"seconds": 40.0, "pages": 1}),
                              ("B_x_moyen", {"seconds": 2.0, "pages": 1, "paddle_cache": {"hits": 1, "misses": 0}}),
                              ("C_x_fort", {"seconds": 50.0, "pages": 1, "paddle_cache": {"hits": 0, "misses": 1}})):
                (root / name).mkdir()
                (root / name / "document.txt").write_text("Texte.", encoding="utf-8")
                (root / name / "run.json").write_text(json.dumps(run), encoding="utf-8")
            truth = {doc: {"pages": [[]], "footers": [[]]} for doc in ("A_x", "B_x", "C_x")}
            with mock.patch.object(score, "page_scores", return_value={}), \
                    mock.patch.object(score, "aggregate", return_value=scores), \
                    contextlib.redirect_stdout(io.StringIO()) as table:
                rows, times = score.score_delivered(root, truth, ["moyen", "fort"], ["A", "B", "C"])
                score.print_table("essai", rows, times, ["moyen", "fort"])
        speeds = {line.split("|")[2].strip(): line.split("|")[-2].strip() for line in table.getvalue().splitlines()[2:]}
        self.assertEqual(speeds, {"moyen": "cache", "fort": "50", "total": "cache"})


if __name__ == "__main__":
    unittest.main()
