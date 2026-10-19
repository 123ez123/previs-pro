"""Temporary-fixture tests for the advisory shot-language review."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import shot_language_review as review


def shot(sid, seq="Q1", scene="S1", beat="B1", speaker=None, line=None, offscreen=False,
         subject="listener.head", framing="CU", moves=None, focus="", actions=None, **dp_extra):
    dialogue = [] if speaker is None else [{"char": speaker, "line": line or "短句", "offscreen": offscreen}]
    director_shot = {
        "id": sid, "seq": seq, "scene": scene, "beat": beat,
        "subject": subject, "shot_size": framing,
        "audience_focus": focus, "actions": actions or [], "dialogue": dialogue,
    }
    camera = {"id": sid, "subject": subject, "framing": framing, "placement": "front",
              "height": "eye", "moves": moves or [{"type": "static"}], "motivation": "固定以听取反应"}
    camera.update(dp_extra)
    return director_shot, camera


class ShotLanguageReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.director = {"scenes": [], "shots": []}
        self.dp = {"shots": []}

    def add(self, pair):
        d, p = pair
        self.director["shots"].append(d)
        self.dp["shots"].append(p)

    def write(self, timing=None):
        (self.project / "director.json").write_text(json.dumps(self.director, ensure_ascii=False), encoding="utf-8")
        (self.project / "dp.json").write_text(json.dumps(self.dp, ensure_ascii=False), encoding="utf-8")
        if timing is not None:
            (self.project / "timing.json").write_text(json.dumps(timing, ensure_ascii=False), encoding="utf-8")

    def codes(self):
        return {x["code"] for x in review.review_project(self.project)["issues"]}

    def test_flags_long_full_line_on_listener_closeup_with_evidence(self):
        self.add(shot("SH01", speaker="oy", line="一整段台词。", subject="signal.head", framing="CU"))
        self.write({"shots": [{"id": "SH01", "dur": 9.0,
                                "lines": [{"key": "SH01_0", "shot": "SH01", "char": "oy", "dur": 8.0, "offscreen": True}]}],
                    "lines": [{"key": "SH01_0", "shot": "SH01", "char": "oy", "dur": 8.0, "offscreen": False}]})
        report = review.review_project(self.project)
        issue = next(x for x in report["issues"] if x["code"] == "LONG_LISTENER_DIALOGUE")
        self.assertEqual(issue["severity"], "REVIEW")
        self.assertEqual(issue["evidence"]["speaker"], "oy")
        self.assertEqual(issue["evidence"]["subject"], "signal.head")
        self.assertAlmostEqual(issue["evidence"]["line_duration_sec"], 8.0)
        self.assertTrue(issue["evidence"]["offscreen"])

    def test_long_offscreen_reaction_wording_needs_explicit_reason_to_suppress(self):
        d, p = shot("SH01", speaker="oy", line="完整长句。", subject="signal.head", framing="MCU",
                    focus="听者反应中持续看向对方")
        self.add((d, p))
        self.write({"shots": [{"id": "SH01", "dur": 9.0,
                                "lines": [{"key": "SH01_0", "dur": 8.0, "offscreen": True}]}]})
        report = review.review_project(self.project)
        self.assertIn("LONG_LISTENER_DIALOGUE", {x["code"] for x in report["issues"]})

        d["camera_motion"] = {"hold_reason": "保留听者听完整段后从防备转为犹豫的反应"}
        self.write({"shots": [{"id": "SH01", "dur": 9.0,
                                "lines": [{"key": "SH01_0", "dur": 8.0, "offscreen": True}]}]})
        report = review.review_project(self.project)
        self.assertNotIn("LONG_LISTENER_DIALOGUE", {x["code"] for x in report["issues"]})

    def test_explicit_offscreen_insert_is_legal_and_read_only(self):
        self.add(shot("SH01", speaker="oy", line="冰麒麟。", offscreen=True,
                      subject="prop:book", framing="INSERT", moves=[{"type": "push_in"}]))
        self.write({"shots": [{"id": "SH01", "dur": 1.1}],
                    "lines": [{"key": "SH01_0", "shot": "SH01", "char": "oy", "dur": 0.7, "offscreen": True}]})
        before = {p.name: p.read_bytes() for p in self.project.iterdir()}
        report = review.review_project(self.project)
        self.assertNotIn("DIALOGUE_SUBJECT_REVIEW", {x["code"] for x in report["issues"]})
        self.assertIn("EXPLICIT_OFFSCREEN_DIALOGUE", {x["code"] for x in report["legitimate_choices"]})
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.project.iterdir()})

    def test_short_explained_listener_reaction_is_not_flagged(self):
        self.add(shot("SH01", speaker="oy", subject="signal.head", framing="MCU",
                      focus="镜头明确停留在听者反应，短句落下后观察对方眼神"))
        self.write({"shots": [{"id": "SH01", "dur": 2.5}],
                    "lines": [{"key": "SH01_0", "shot": "SH01", "char": "oy", "dur": 1.4, "offscreen": False}]})
        report = review.review_project(self.project)
        self.assertFalse(report["issues"])
        self.assertIn("INTENTIONAL_REACTION_COVERAGE", {x["code"] for x in report["legitimate_choices"]})

    def test_ots_foreground_relation_and_group_coverage_are_legal_choices(self):
        d, p = shot("SH01", speaker="oy", subject="signal.head", framing="MCU",
                    focus="镜头明确停留在听者反应", placement="ots", over="oy")
        d2, p2 = shot("SH02", seq="Q2", speaker="teacher", subject="students", framing="ELS")
        p2["also_in_frame"] = ["teacher.head"]
        self.add((d, p))
        self.add((d2, p2))
        self.write({"shots": [{"id": "SH01", "dur": 2}, {"id": "SH02", "dur": 2}], "lines": []})
        report = review.review_project(self.project)
        self.assertFalse(report["issues"])
        codes = {x["code"] for x in report["legitimate_choices"]}
        self.assertIn("INTENTIONAL_REACTION_COVERAGE", codes)
        self.assertIn("SPEAKER_LISTED_IN_GROUP_COVERAGE", codes)

    def test_explicit_review_note_can_explain_sustained_listener_closeup(self):
        d, p = shot("SH01", speaker="oy", line="一整段台词。", subject="signal.head", framing="CU")
        d["review_note"] = "整句保留听者反应，台词信息刻意落在其表情变化上"
        self.add((d, p))
        self.write({"shots": [{"id": "SH01", "dur": 9.0}],
                    "lines": [{"key": "SH01_0", "shot": "SH01", "char": "oy", "dur": 8.0, "offscreen": False}]})
        report = review.review_project(self.project)
        self.assertFalse(report["issues"])
        self.assertIn("EXPLICIT_REVIEW_NOTE", {x["code"] for x in report["legitimate_choices"]})

    def test_closeup_and_els_runs_are_reported_separately(self):
        for i in range(3):
            self.add(shot(f"CU{i}", seq="Q1", scene="S1", beat=f"B{i}", subject="oy.head", framing="MCU"))
            self.dp["shots"][-1]["subject"] = "oy.head"
            self.dp["shots"][-1]["framing"] = "MCU"
        for i in range(2):
            self.add(shot(f"W{i}", seq="Q2", scene="S2", beat=f"C{i}", subject="group", framing="ELS"))
            self.dp["shots"][-1]["subject"] = "group"
            self.dp["shots"][-1]["framing"] = "ELS"
        timing = {"shots": [{"id": f"CU{i}", "dur": 3.0} for i in range(3)] +
                            [{"id": f"W{i}", "dur": 5.0} for i in range(2)], "lines": []}
        self.write(timing)
        codes = self.codes()
        self.assertIn("LONG_CLOSEUP_RUN", codes)
        self.assertIn("LONG_ELS_RUN", codes)

    def test_action_beat_only_static_close_has_evidence_and_optional_advice(self):
        d, p = shot("SH01", scene="S1", beat="B1", subject="oy.hand", framing="CU",
                    moves=[{"type": "static"}], actions=[{"actor": "oy", "intent": "抓紧钥匙"}])
        d["actions"] = [{"actor": "oy", "intent": "抓紧钥匙"}]
        self.director["scenes"] = [{"scene_id": "S1", "emotional_curve": []}]
        self.add((d, p))
        self.write({"shots": [{"id": "SH01", "dur": 2.0}], "lines": []})
        issue = next(x for x in review.review_project(self.project)["issues"] if x["code"] == "ACTION_BEAT_COVERAGE_REVIEW")
        self.assertEqual(issue["evidence"]["shots"], ["SH01"])
        self.assertIn("optional_director_question", issue)

    def test_emotional_turn_with_unchanged_coverage_is_advisory(self):
        self.director["scenes"] = [{"scene_id": "S1", "emotional_curve": [
            {"beat": "B1", "tension": 1, "tone": "calm"},
            {"beat": "B2", "tension": 4, "tone": "fear"},
        ]}]
        self.add(shot("SH01", scene="S1", beat="B1", subject="oy.head", framing="MS", focus="平静"))
        self.add(shot("SH02", scene="S1", beat="B2", subject="oy.head", framing="MS", focus="害怕"))
        self.write({"shots": [{"id": "SH01", "dur": 2}, {"id": "SH02", "dur": 2}], "lines": []})
        issue = next(x for x in review.review_project(self.project)["issues"] if x["code"] == "EMOTIONAL_TURN_COVERAGE_REVIEW")
        self.assertEqual(issue["evidence"]["boundary_shots"], ["SH01", "SH02"])

    def test_motivated_repeated_push_family_is_not_a_generic_warning(self):
        for i, motivation in enumerate(("发现远处目标", "意识到危险", "决定采取行动")):
            d, p = shot(f"SH{i+1:02}", scene="S1", beat=f"B{i+1}", subject="oy.head", framing="MLS",
                        moves=[{"type": "push_in"}], focus=motivation)
            p["motivation"] = motivation
            self.add((d, p))
        self.write({"shots": [{"id": f"SH{i+1:02}", "dur": 2} for i in range(3)], "lines": []})
        codes = self.codes()
        self.assertFalse(any("REPEATED" in code for code in codes))
        self.assertFalse(any("ACTION_BEAT_COVERAGE" in code for code in codes))

    def test_exact_unexplained_repeated_coverage_has_evidence_but_motivated_run_does_not(self):
        for i in range(3):
            d, p = shot(f"SH{i+1:02}", scene="S1", beat=f"B{i+1}", subject="oy.head", framing="MS",
                        moves=[{"type": "static"}])
            p["motivation"] = "持续观察"  # same motive; exact same full signature
            self.add((d, p))
        self.write({"shots": [{"id": f"SH{i+1:02}", "dur": 2.2} for i in range(3)], "lines": []})
        report = review.review_project(self.project)
        issue = next(x for x in report["issues"] if x["code"] == "REPEATED_COVERAGE_RUN_REVIEW")
        self.assertEqual(issue["evidence"]["shots"], ["SH01", "SH02", "SH03"])
        self.assertEqual(len(report["repeated_coverage_runs"]), 1)
        profile = report["sequence_summaries"][0]["camera_profiles"][0]
        self.assertIn("angle_height", profile)
        self.assertIn("placement", profile)

    def test_cli_writes_report_without_failing_on_review_items(self):
        self.add(shot("SH01", speaker="oy", subject="signal.head", framing="CU"))
        self.write()
        output = self.project / "report.json"
        code = review.main([str(self.project), "--output", str(output)])
        self.assertEqual(code, 0)
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "read_only_advisory")
        self.assertIn("DIALOGUE_SUBJECT_REVIEW", {x["code"] for x in report["issues"]})


if __name__ == "__main__":
    unittest.main()
