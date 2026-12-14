"""BAZ-01: isolated orchestrator tests; no GUI, real DB or paid API."""
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import acceptance_orchestrator as orch


class TestBazisJobIsolation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / "base"
        self.gateway = self.root / "gateway"
        self.confirmed = self.root / "confirmed.json"
        self.library = self.root / "library"
        self.library.mkdir()
        self.lib = self.library / "lib.b3d"
        self.lib.write_text("fake library")
        self.gateway.mkdir()
        from scripts.bazis_module_selector import digest
        rows = [{"id": f"{width}-{height}-{depth}", "type": "lower_base", "construction_id": "door",
                 "features": {"facades": 1, "drawers": 0}, "root": "library", "path": "lib.b3d",
                 "status": "reviewed", "reviewed_by": "fixture", "evidence": "fixture",
                 "sha256": digest(self.lib), "measured_mm": {"width": width, "height": height, "depth": depth}}
                for width, height, depth in ((600, 720, 560), (650, 720, 560),
                                              (600, 725, 560), (600, 720, 565))]
        (self.gateway / "reviewed_modules.json").write_text(json.dumps({"schema_version": 1, "modules": rows}))
        self.confirmed.write_text(json.dumps({"modules": [{"type": "lower_base", "construction_id": "door", "facades": 1, "drawers": 0, "library_width_mm": 600, "height_mm": 720, "depth_mm": 560}]}))
        self.base.mkdir()
        (self.base / "MODEL_COST.json").write_text(json.dumps({"cost_default_30": 999999}))
        self.addCleanup(patch.stopall)
        patch.multiple(orch, BASE=self.base, GATEWAY=self.gateway,
                       CONFIRMED=self.confirmed, LIBRARY_ROOT=self.library,
                       INDEX=self.root / "no-index.csv").start()
        self.job_status = "success"
        self.reply_id = None
        self.make_model = True
        self.mode = "success"
        self.geometry_mode = "success"
        self.run = patch.object(orch.subprocess, "run", side_effect=self.fake_pipeline).start()
        # Emulate a gateway only after the inbox request is atomically published.
        patch.object(orch.time, "sleep", side_effect=self.fake_gateway).start()

    def fake_gateway(self, _):
        for path in (self.gateway / "inbox").glob("*.json"):
            job = json.loads(path.read_text(encoding="utf-8"))
            out = self.gateway / "outbox" / path.name
            if out.exists():
                continue
            if self.make_model:
                Path(job["save_to"]).write_text("mock b3d")
            # Independent fixed fixture: the model stays 600 mm wide even
            # if the request asks for 650 mm. Never echo expected dimensions.
            records = [{"request_index": i, "bounds_mm": {
                "min": [m["x"], m["y"], m["z"]],
                "max": [m["x"] + 600, m["y"] + 720, m["z"] + 560]}}
                for i, m in enumerate(job["modules"])]
            if self.geometry_mode == "missing":
                records = []
            if self.geometry_mode == "bad_index":
                records[0]["request_index"] = 99
            if self.geometry_mode == "bad_bounds":
                records[0]["bounds_mm"]["max"][0] = float("nan")
            if self.geometry_mode == "legacy":
                records = [{"id": "legacy"}]
            out.write_text(json.dumps({"status": self.job_status,
                                       "job_id": self.reply_id or job["job_id"],
                                       "geometry_contract": 0 if self.geometry_mode == "legacy" else 1,
                                       "modules": records,
                                       "panels": [{"w": 600, "h": 700}]}))

    def fake_pipeline(self, *args, **kwargs):
        env = kwargs["env"]
        out = Path(env["MODEL_OUTPUT_DIR"])
        if self.mode == "timeout":
            raise subprocess.TimeoutExpired(args[0], 300)
        if self.mode == "failed":
            return subprocess.CompletedProcess(args[0], 1, "", "failure")
        if self.mode != "missing":
            (out / "MODEL_SPEC.csv").write_text("name\npanel\n")
            (out / "MODEL_COST.json").write_text(json.dumps({
                "job_id": "other" if self.mode == "wrong_job" else env["MODEL_JOB_ID"],
                "model": env["MODEL_PATH"], "model_file": env["MODEL_FILE"],
                "objects": 1, "known_purchase_cost_rub": "500.00",
                "complete": False, "can_issue_kp": False, "price_version": "test"}))
        return subprocess.CompletedProcess(args[0], 0, "", "")

    def execute(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = orch.main()
        data = json.loads(stdout.getvalue())
        self.assertEqual(json.loads(Path(data["result_path"]).read_text(encoding="utf-8")), data)
        self.assertFalse(data["can_issue_kp"])
        return code, data

    def assert_failure(self, error):
        code, result = self.execute()
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"], error)
        self.assertNotIn("cost_30", result)
        self.assertEqual(json.loads((self.base / "MODEL_COST.json").read_text())["cost_default_30"], 999999)

    def test_failed_process_never_uses_stale_price(self):
        self.mode = "failed"
        self.assert_failure("pipeline_failed")

    def test_success_without_artifacts_is_failure(self):
        self.mode = "missing"
        self.assert_failure("pipeline_artifacts_missing")

    def test_foreign_pipeline_job_is_rejected(self):
        self.mode = "wrong_job"
        self.assert_failure("pipeline_job_mismatch")

    def test_gateway_failure_stops_pipeline(self):
        self.job_status = "error"
        self.assert_failure("gateway_failed")
        self.run.assert_not_called()

    def test_foreign_gateway_job_is_rejected(self):
        self.reply_id = "other"
        self.assert_failure("gateway_job_mismatch")
        self.run.assert_not_called()

    def test_missing_model_is_failure(self):
        self.make_model = False
        self.assert_failure("model_missing")

    def test_timeout_does_not_return_price(self):
        self.mode = "timeout"
        self.assert_failure("pipeline_timeout")

    def test_jobs_do_not_share_artifacts(self):
        code_a, a = self.execute()
        code_b, b = self.execute()
        self.assertEqual((code_a, code_b), (0, 0))
        self.assertNotEqual(a["job_id"], b["job_id"])
        self.assertNotEqual(a["model"], b["model"])
        self.assertNotEqual(a["cost_path"], b["cost_path"])
        self.assertEqual((a["status"], b["status"]), ("preliminary", "preliminary"))
        self.assertEqual((a["known_purchase_cost_rub"], b["known_purchase_cost_rub"]), ("500.00", "500.00"))
        self.assertNotIn("cost_30", a)

    def test_unsupported_module_is_not_silently_removed(self):
        self.confirmed.write_text(json.dumps({"modules": [{"type": "lower_base", "construction_id": "door", "facades": 1, "drawers": 0, "library_width_mm": 600, "height_mm": 720, "depth_mm": 560}, {"type": "unknown"}]}))
        self.assert_failure("unsupported_or_missing_module")
        self.run.assert_not_called()

    def test_confirmed_650_cannot_be_priced_as_600(self):
        self.confirmed.write_text(json.dumps({"modules": [{"type": "lower_base", "construction_id": "door", "facades": 1, "drawers": 0,
            "library_width_mm": 600, "confirmed_width_mm": 650, "height_mm": 720, "depth_mm": 560}]}))
        self.assert_failure("module_dimension_mismatch")
        self.run.assert_not_called()
        request = json.loads(next((self.gateway / "inbox").glob("*.json")).read_text())
        self.assertEqual(request["modules"][0]["expected_mm"]["width"], 650)

    def test_depth_and_height_are_checked(self):
        for key in ("depth_mm", "height_mm"):
            with self.subTest(key=key):
                module = {"type": "lower_base", "construction_id": "door", "facades": 1, "drawers": 0, "library_width_mm": 600, "height_mm": 720, "depth_mm": 560}
                module[key] += 5
                self.confirmed.write_text(json.dumps({"modules": [module]}))
                self.assert_failure("module_dimension_mismatch")
        self.run.assert_not_called()

    def test_missing_dimensions_are_not_guessed(self):
        self.confirmed.write_text(json.dumps({"modules": [{"type": "lower_base", "construction_id": "door", "facades": 1, "drawers": 0, "library_width_mm": 600}]}))
        self.assert_failure("invalid_confirmed_dimensions")
        self.run.assert_not_called()

    def test_missing_module_measurements_block_pricing(self):
        self.geometry_mode = "missing"
        self.assert_failure("geometry_unverified")
        self.run.assert_not_called()

    def test_wrong_module_index_blocks_pricing(self):
        self.geometry_mode = "bad_index"
        self.assert_failure("geometry_unverified")
        self.run.assert_not_called()

    def test_nonfinite_bounds_block_pricing(self):
        self.geometry_mode = "bad_bounds"
        self.assert_failure("geometry_unverified")
        self.run.assert_not_called()

    def test_old_gateway_without_geometry_contract_blocks_pricing(self):
        self.geometry_mode = "legacy"
        self.assert_failure("geometry_unverified")
        self.run.assert_not_called()

    def test_job_exports_partial_tree_specification(self):
        code, result = self.execute()
        self.assertEqual(code, 0)
        self.assertFalse(result["specification_complete"])
        path = Path(result["specification_path"])
        self.assertEqual(path.parent, Path(result["result_path"]).parent)
        spec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(spec["job_id"], result["job_id"])
        self.assertEqual(spec["model_file"], result["model"])
        self.assertFalse(spec["complete"])
        self.assertIn("нет исходного дерева объектов", spec["warnings"])
