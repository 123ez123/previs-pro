"""Synthetic regression tests for dynamic continuity diagnostics."""
import sys
from pathlib import Path
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import review_continuity as continuity


def sample(frame, camera, a, b, actors=("A", "B")):
    return {"frame": frame, "camera": camera, "actors": {actors[0]: a, actors[1]: b}}


def rules(shots, actors=("A", "B"), crossings=()):
    return {"groups": [{"id": "dialogue", "actors": list(actors), "shots": list(shots),
                        "axis_cross_shots": list(crossings)}]}


def evidence(shot_samples):
    return {"shots": {sid: {"samples": samples} for sid, samples in shot_samples.items()}}


class ContinuityTests(unittest.TestCase):
    def test_dynamic_actor_line_catches_flip_a_fixed_reference_axis_can_miss(self):
        # Camera stays on the same side of a fixed world-X reference. The
        # actual A-B actor line rotates through the samples, so the shot has
        # crossed its live axis and must not be reported as stable.
        ev = evidence({"SH01": [
            sample(1, [0, 1, 0], [0, 0, 0], [1, 0, 0]),
            sample(12, [0, 1, 0], [0, 0, 0], [-1, 0, 0]),
            sample(24, [0, 1, 0], [0, 0, 0], [-1, 0, 0]),
        ]})
        report = continuity.audit(rules(["SH01"]), ev)
        shot = report["groups"][0]["shots"][0]
        self.assertEqual(shot["status"], "within_shot_crossing")
        self.assertEqual([s["side"] for s in shot["samples"]], [1, -1, -1])

    def test_adjacent_shots_detect_side_flip_across_sequence_boundary(self):
        ev = evidence({
            "SH01": [sample(1, [0, 1, 0], [0, 0, 0], [1, 0, 0])],
            "SH02": [sample(25, [0, -1, 0], [0, 0, 0], [1, 0, 0])],
        })
        report = continuity.audit(rules(["SH01", "SH02"]), ev)
        trans = report["groups"][0]["transitions"][0]
        self.assertEqual(trans["status"], "side_change")
        self.assertEqual(report["summary"]["undeclared_cut_side_changes"], 1)

    def test_explicit_axis_cross_is_reported_as_declared_not_suppressed(self):
        ev = evidence({
            "SH01": [sample(1, [0, 1, 0], [0, 0, 0], [1, 0, 0])],
            "SH02": [sample(25, [0, -1, 0], [0, 0, 0], [1, 0, 0])],
        })
        report = continuity.audit(rules(["SH01", "SH02"], crossings=["SH02"]), ev)
        self.assertEqual(report["groups"][0]["transitions"][0]["status"], "declared_axis_cross")
        self.assertTrue(report["groups"][0]["shots"][1]["declared_axis_cross"])

    def test_near_axis_and_missing_sample_are_insufficient_not_pass(self):
        ev = evidence({
            "SH01": [sample(1, [0.5, 0.01, 0], [0, 0, 0], [1, 0, 0])],
            "SH02": [],
        })
        report = continuity.audit(rules(["SH01", "SH02"]), ev, near_axis_m=0.1)
        shots = report["groups"][0]["shots"]
        self.assertEqual(shots[0]["status"], "insufficient_evidence")
        self.assertEqual(shots[0]["samples"][0]["status"], "near_axis")
        self.assertEqual(shots[1]["status"], "insufficient_evidence")
        self.assertEqual(report["groups"][0]["transitions"][0]["status"], "insufficient_evidence")

    def test_duplicate_and_unknown_shots_and_missing_actor_roots_are_reported(self):
        r = rules(["SH01", "SH01", "SH99"], actors=("A", "C"))
        ev = evidence({"SH01": [sample(1, [0, 1, 0], [0, 0, 0], [1, 0, 0], actors=("A", "B"))]})
        errors = continuity.validate_rules(r, ev)
        self.assertTrue(any("duplicate shot id" in x for x in errors))
        self.assertTrue(any("unknown shot id in evidence: SH99" in x for x in errors))
        report = continuity.audit(rules(["SH01"], actors=("A", "C")), ev)
        first = report["groups"][0]["shots"][0]
        self.assertEqual(first["status"], "insufficient_evidence")
        self.assertEqual(first["samples"][0]["missing_actors"], ["C"])

    def test_duplicate_actor_id_is_rejected(self):
        errors = continuity.validate_rules(rules(["SH01"], actors=("A", "A")))
        self.assertTrue(any("different actors" in x for x in errors))


if __name__ == "__main__":
    unittest.main()
