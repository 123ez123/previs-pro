"""Independent temporary fixtures: no project or skill example is modified."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import preflight


def fixture():
    return {
        "sets.json": {
            "actors": {"child": {"height": 1.3}},
            "vehicles": {"boat": {"type": "boat", "size": [4, 1.5, 0.6], "seats": [0]}},
            "props": {}, "doors": {}, "locations": {"yard": {"prims": []}},
        },
        "blocking.json": {"fps": 24, "sequences": [{"id": "Q1", "location": "yard", "tracks": [
            {"vehicle": "boat", "events": [{"t": 0, "op": "place", "pos": [10, 10, 0]}]},
            {"actor": "child", "events": [{"t": 0, "op": "place", "pos": [0, 0, 0]}]},
        ]}]},
        "director.json": {"scenes": [], "shots": [
            {"id": "SH01", "seq": "Q1", "subject": "child.head", "dur": 5, "dialogue": []},
        ]},
        "dp.json": {"shots": [{"id": "SH01", "subject": "child.head"}]},
    }


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.data = fixture()

    def write(self):
        for name, value in self.data.items():
            (self.project / name).write_text(json.dumps(value), encoding="utf-8")

    def events(self):
        return self.data["blocking.json"]["sequences"][0]["tracks"][1]["events"]

    def run_check(self):
        self.write()
        return preflight.check_project(self.project)

    def codes(self, report):
        return {i["code"] for i in report["issues"]}

    def ride(self):
        self.events().append({"t": 0, "op": "ride", "vehicle": "boat", "seat": 0, "pose": "stand"})

    def test_clean_project_ignores_stale_timing_and_does_not_write(self):
        self.write()
        (self.project / "timing.json").write_text("stale invalid json", encoding="utf-8")
        (self.project / "spec.json").write_text('{"must_not_change": true}', encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.project.iterdir()}
        report = preflight.check_project(self.project)
        self.assertTrue(report["passed"])
        self.assertEqual(report["error_count"], 0)
        self.assertTrue(report["formal_delivery_review_required"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.project.iterdir()})

    def test_rider_turn_is_a_confirmed_error(self):
        self.ride()
        self.events().append({"t": "SH01+1", "op": "turn", "yaw": 90, "dur": 1})
        report = self.run_check()
        self.assertFalse(report["preview_allowed"])
        issue = next(i for i in report["issues"] if i["code"] == "RIDER_TURN_OVERRIDDEN")
        self.assertEqual(issue["severity"], "ERROR")
        self.assertEqual(issue["evidence"]["vehicles"], ["boat"])

    def test_partial_attachment_is_warning_not_full_coverage_error(self):
        self.ride()
        self.events().extend([
            {"t": 1, "op": "turn", "yaw": 90, "dur": 2},
            {"t": 1.5, "op": "alight", "to": [12, 10], "dur": 0.75},
        ])
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertIn("RIDER_ACTION_PARTLY_OVERRIDDEN", self.codes(report))
        self.assertNotIn("RIDER_TURN_OVERRIDDEN", self.codes(report))

    def test_turn_after_place_detaches_and_is_not_misreported(self):
        self.ride()
        self.events().extend([
            {"t": 1, "op": "place", "pos": [10, 10, 0], "yaw": 0},
            {"t": 2, "op": "turn", "yaw": 90, "dur": 1},
        ])
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertNotIn("RIDER_TURN_OVERRIDDEN", self.codes(report))

    def test_out_of_order_event_list_uses_resolved_time(self):
        self.events().extend([
            {"t": 3, "op": "ride", "vehicle": "boat", "pose": "stand"},
            {"t": 1, "op": "turn", "yaw": 90, "dur": 0.5},
        ])
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertNotIn("RIDER_TURN_OVERRIDDEN", self.codes(report))

    def test_rider_move_is_also_overridden(self):
        self.ride()
        self.events().append({"t": 1, "op": "move", "to": [1, 0], "verb": "walk", "show_in": "SH01"})
        self.assertIn("RIDER_MOVE_OVERRIDDEN", self.codes(self.run_check()))

    def test_vehicle_turn_is_supported(self):
        track = self.data["blocking.json"]["sequences"][0]["tracks"][0]
        track["events"].append({"t": 1, "op": "turn", "yaw": 90, "dur": 1})
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertNotIn("RIDER_TURN_OVERRIDDEN", self.codes(report))

    def test_3d_move_warning_allows_preview(self):
        self.events().append({"t": 1, "op": "move", "to": [1, 0, 0.7], "verb": "walk"})
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["status"], "REVIEW")
        self.assertIn("PATH_Z_IGNORED", self.codes(report))

    def test_2d_move_has_no_height_warning(self):
        self.events().append({"t": 1, "op": "move", "to": [1, 0], "verb": "walk", "face": False})
        self.assertNotIn("PATH_Z_IGNORED", self.codes(self.run_check()))

    def test_unknown_references_and_inactive_actor_are_errors(self):
        self.data["sets.json"]["actors"]["untracked"] = {"height": 1.7}
        self.data["dp.json"]["shots"][0]["also_in_frame"] = ["untracked.head", "veh:missing"]
        report = self.run_check()
        self.assertIn("INACTIVE_REFERENCE", self.codes(report))
        self.assertIn("UNKNOWN_REFERENCE", self.codes(report))

    def test_director_concept_alias_does_not_block_valid_dp_coordinate(self):
        self.data["director.json"]["shots"][0]["subject"] = "point:clock"
        self.data["dp.json"]["shots"][0]["subject"] = [0, 0, 2]
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertIn("DIRECTOR_UNKNOWN_REFERENCE", self.codes(report))

    def test_unknown_pose_name_errors_and_unknown_pose_field_warns(self):
        self.events().append({"t": 1, "op": "pose", "pose": {"head_yaw": 90}, "dur": 1})
        report = self.run_check()
        self.assertTrue(report["passed"], report)
        self.assertIn("POSE_JOINT_IGNORED", self.codes(report))
        self.events()[-1]["pose"] = "not_a_pose"
        self.assertIn("UNKNOWN_POSE", self.codes(self.run_check()))

    def test_malformed_structures_report_instead_of_crashing(self):
        mutations = [
            lambda d: d["blocking.json"].update(sequences={}),
            lambda d: d["blocking.json"]["sequences"][0].update(location=[]),
            lambda d: d["director.json"]["shots"][0].update(seq=[]),
            lambda d: d["blocking.json"]["sequences"][0]["tracks"][1]["events"][0].update(op=[]),
            lambda d: d["blocking.json"]["sequences"][0]["tracks"][1]["events"][0].update(show_in=[]),
            lambda d: d["sets.json"]["actors"].update(child=[]),
            lambda d: d["dp.json"].update(shots=[]),
        ]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.data = copy.deepcopy(fixture())
                mutate(self.data)
                report = self.run_check()
                self.assertFalse(report["passed"], report)

    def test_invalid_json_missing_file_and_nan_report_errors(self):
        self.write()
        (self.project / "sets.json").write_text("{broken", encoding="utf-8")
        self.assertIn("INPUT_READ", self.codes(preflight.check_project(self.project)))
        (self.project / "sets.json").unlink()
        self.assertIn("INPUT_READ", self.codes(preflight.check_project(self.project)))
        self.data["sets.json"]["actors"]["child"]["height"] = float("nan")
        self.assertIn("INPUT_READ", self.codes(self.run_check()))

    def test_original_motion_compile_failure_is_not_swallowed(self):
        self.events().append({"t": "@no_such_marker+1", "op": "turn", "yaw": 90})
        self.assertIn("MOTION_COMPILE", self.codes(self.run_check()))

    def test_cli_report_and_exit_codes(self):
        self.write()
        target = self.project / "run" / "preflight.json"
        cmd = [sys.executable, str(TOOLS / "preflight.py"), str(self.project), "--output", str(target)]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(cmd, text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), json.loads(target.read_text(encoding="utf-8")))
        self.ride()
        self.events().append({"t": 1, "op": "turn", "yaw": 90})
        self.write()
        result = subprocess.run(cmd, text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["passed"])

    def test_cli_will_not_overwrite_project_input(self):
        self.write()
        target = self.project / "sets.json"
        before = target.read_bytes()
        result = subprocess.run([sys.executable, str(TOOLS / "preflight.py"), str(self.project), "--output", str(target)], text=True, capture_output=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(target.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
