import ast
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "colab" / "run_from_json_cell.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))


def compile_nodes(nodes):
    module = ast.Module(body=list(nodes), type_ignores=[])
    ast.fix_missing_locations(module)
    return compile(module, str(SOURCE), "exec")


def load_preflight():
    node = next(
        n for n in TREE.body
        if isinstance(n, ast.FunctionDef) and n.name == "find_missing_reusable_shots"
    )
    namespace = {"Path": Path}
    exec(compile_nodes([node]), namespace)
    return namespace["find_missing_reusable_shots"]


def main_loop_nodes():
    """Top-level statements from 't_all = ...' through the first 'for shot in SHOTS' loop."""
    start = next(
        i for i, n in enumerate(TREE.body)
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "t_all" for t in n.targets)
    )
    end = next(
        i for i, n in enumerate(TREE.body)
        if i > start and isinstance(n, ast.For) and getattr(n.iter, "id", None) == "SHOTS"
    )
    return TREE.body[start:end + 1]


SHOTS = [{"id": f"ep01_s0{i}", "title": f"t{i}", "seed": i, "prompt": "p"} for i in range(1, 5)]


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.preflight = load_preflight()
        self.out_dir = Path("/fake/out")

    def fake_exists(self, present):
        paths = {self.out_dir / f"{sid}.mp4" for sid in present}
        calls = []

        def exists(path):
            calls.append(path)
            return path in paths

        return exists, calls

    def test_empty_selection_skips_checks(self):
        exists, calls = self.fake_exists([])
        self.assertEqual(self.preflight(SHOTS, [], self.out_dir, exists), [])
        self.assertEqual(calls, [])

    def test_all_selected_needs_no_reusable_files(self):
        exists, _ = self.fake_exists([])
        ids = [s["id"] for s in SHOTS]
        self.assertEqual(self.preflight(SHOTS, ids, self.out_dir, exists), [])

    def test_mixed_selection_with_all_files_present(self):
        exists, calls = self.fake_exists(["ep01_s01", "ep01_s03", "ep01_s04"])
        self.assertEqual(self.preflight(SHOTS, ["ep01_s02"], self.out_dir, exists), [])
        self.assertNotIn(self.out_dir / "ep01_s02.mp4", calls)

    def test_reports_every_missing_file_including_later_shots(self):
        exists, _ = self.fake_exists(["ep01_s01"])
        missing = self.preflight(SHOTS, ["ep01_s02"], self.out_dir, exists)
        self.assertEqual(missing, [
            ("ep01_s03", self.out_dir / "ep01_s03.mp4"),
            ("ep01_s04", self.out_dir / "ep01_s04.mp4"),
        ])

    def test_mp4_alone_is_enough_without_cached_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for sid in ("ep01_s01", "ep01_s03", "ep01_s04"):
                (out_dir / f"{sid}.mp4").write_bytes(b"0")
            self.assertEqual(self.preflight(SHOTS, ["ep01_s02"], out_dir), [])


class MainLoopPreflightTest(unittest.TestCase):
    def run_main(self, only_ids, present):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out_dir = Path(tmp.name)
        for sid in present:
            (out_dir / f"{sid}.mp4").write_bytes(b"0")
        calls = []

        def fake_run_shot(shot, prev_last):
            calls.append(shot["id"])
            mp4 = out_dir / f"{shot['id']}.mp4"
            return mp4, out_dir / "f.png", out_dir / "l.png", 0.0

        namespace = {
            "time": __import__("time"),
            "json": json,
            "Path": Path,
            "OUT_DIR": out_dir,
            "SHOTS": SHOTS,
            "ONLY_IDS": only_ids,
            "run_shot": fake_run_shot,
            "find_missing_reusable_shots": load_preflight(),
        }
        error = None
        try:
            exec(compile_nodes(main_loop_nodes()), namespace)
        except FileNotFoundError as exc:
            error = exc
        return calls, out_dir, error

    def test_missing_later_file_stops_before_generation_or_progress(self):
        calls, out_dir, error = self.run_main(["ep01_s01"], ["ep01_s02"])
        self.assertIsNotNone(error)
        self.assertIn("ep01_s03", str(error))
        self.assertIn("ep01_s04", str(error))
        self.assertEqual(calls, [])
        self.assertFalse((out_dir / "progress.json").exists())

    def test_valid_targeted_redraw_runs_every_shot(self):
        calls, out_dir, error = self.run_main(["ep01_s02"], ["ep01_s01", "ep01_s03", "ep01_s04"])
        self.assertIsNone(error)
        self.assertEqual(calls, [s["id"] for s in SHOTS])
        self.assertTrue((out_dir / "progress.json").exists())

    def test_full_render_is_not_preflighted(self):
        calls, _, error = self.run_main([], [])
        self.assertIsNone(error)
        self.assertEqual(calls, [s["id"] for s in SHOTS])


if __name__ == "__main__":
    unittest.main()
