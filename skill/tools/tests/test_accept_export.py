"""验收证据回归：仅使用临时最小项目，不读取或写入T12。"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import accept as acceptance


def dump(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class GateFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="previs-gates-")
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name)/"project"
        self.run = self.project/"run"
        self.run.mkdir(parents=True)
        shots = []; times = []; dp = []; qa = []
        rng = np.random.default_rng(19)
        for index in range(2):
            sid = f"SH{index+1:02d}"; start = index*12+1
            shots.append(dict(id=sid, seq="Q1", proxy_level="box", subject="hero.head",
                              shot_size="MS", angle="eye", dramatic_intent="看见主体",
                              audience_focus="主体", actions=[], dialogue=[]))
            times.append(dict(id=sid, seq="Q1", start=index/2, dur=.5, frames=12,
                              gstart=start, gend=start+11, lines=[]))
            dp.append(dict(id=sid, subject="hero.head", lens_mm=35, moves=[]))
            fm = dict(head_xy=[.5,.5])
            qa.append(dict(id=sid, issues=[], warnings=[], cam_intersections={},
                           frames={tag:dict(fm) for tag in ("first","mid","last")},
                           g13=dict(frozen_runs=[],twos=[]),
                           g13_render=dict(frames=12,near_dup_runs=[],mpdec_drop=0)))
            folder=self.run/"frames"/sid; folder.mkdir(parents=True)
            for number in range(start,start+12):
                Image.fromarray(rng.integers(40,240,(96,128,3),dtype=np.uint8)).save(folder/f"{number:04d}.jpg",quality=95)
            (self.run/"stills").mkdir(exist_ok=True)
            for tag in "abc": Image.new("RGB",(128,96),(170,170,170)).save(self.run/"stills"/f"{sid}_{tag}.png")
        self.timing=dict(fps=24,shots=times,total_sec=1.,events=[])
        self.report=dict(shots=qa,entity_intersections=[],collisions=[],speed=[],action_window=[],
                         head_attach=dict(hero=dict(fails=[],max_sep=0,min_sink=0,frames=24)),
                         g13_film=dict(frames=24,mpdec_drop=0,drop_ratio=0,declared_holds={}),
                         crowd=[],traffic=[],legend=[])
        dump(self.project/"director.json",dict(shots=shots))
        dump(self.project/"dp.json",dict(shots=dp))
        dump(self.project/"timing.json",self.timing)
        dump(self.project/"sets.json",dict(actors=dict(hero=dict(height=1.75,color="#ffff00",desc="主角")),vehicles={},props={},locations={}))
        dump(self.project/"blocking.json",dict(sequences=[]))
        dump(self.project/"lint_report.json",dict(flags=[],unjustified=[],counts=dict(shots=2,pov=0,close=0,insert=0,reaction=0)))
        self.write_report()

    def write_report(self): dump(self.run/"qa_report.json",self.report)

    def gate(self,*args):
        proc=subprocess.run([sys.executable,str(TOOLS/"accept.py"),str(self.project),str(self.run),*args],capture_output=True,text=True)
        return proc,json.loads((self.run/"accept.json").read_text())

    def export(self):
        return subprocess.run([sys.executable,str(TOOLS/"export_edit.py"),str(self.project),str(self.run),str(self.run/"previs.mp4")],capture_output=True,text=True)

    def test_contact_pass_is_not_full_technical_pass(self):
        proc,result=self.gate()
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertTrue(result["passed"]);self.assertFalse(result["full_technical_pass"])
        self.assertIn("ACCEPT CONTACT: PASS",proc.stdout)
        self.assertNotIn("\nACCEPT: PASS",proc.stdout)

    def test_missing_mid_image_is_technical_error(self):
        (self.run/"stills/SH02_b.png").unlink()
        proc,result=self.gate()
        self.assertEqual(proc.returncode,2);self.assertEqual(result["status"],"ERROR")
        self.assertFalse(result["metrics"]["G12 夜景可读"]["pass_"])

    def test_corrupt_mid_image_is_not_a_pass(self):
        (self.run/"stills/SH01_b.png").write_bytes(b"bad image")
        proc,result=self.gate()
        self.assertEqual(proc.returncode,2);self.assertFalse(result["passed"])

    def test_dark_image_keeps_original_threshold_and_quality_exit(self):
        Image.new("RGB",(128,96),0).save(self.run/"stills/SH01_b.png")
        proc,result=self.gate()
        self.assertEqual(proc.returncode,1);self.assertEqual(result["status"],"FAIL")
        self.assertFalse(result["metrics"]["G12 夜景可读"]["pass_"])

    def test_partial_requires_explicit_scope(self):
        self.report["shots"]=self.report["shots"][:1];self.write_report()
        proc,_=self.gate();self.assertEqual(proc.returncode,2)
        proc,result=self.gate("--shots","SH01")
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertTrue(result["coverage"]["partial"]);self.assertFalse(result["full_technical_pass"])
        self.assertIn("ACCEPT CONTACT PARTIAL: PASS",proc.stdout)

    def test_duplicate_report_shot_rejected(self):
        self.report["shots"].append(self.report["shots"][0]);self.write_report()
        proc,_=self.gate();self.assertEqual(proc.returncode,2)

    def test_missing_proxy_cannot_claim_contact_pass(self):
        self.report.pop("g13_film");self.report["shots"][0].pop("g13_render");self.write_report()
        proc,result=self.gate();self.assertEqual(proc.returncode,2);self.assertFalse(result["passed"])

    def test_spec_threshold_still_fails(self):
        spec=self.project/"spec.json";dump(spec,dict(min_pov=1))
        proc,result=self.gate("--spec",str(spec))
        self.assertEqual(proc.returncode,1);self.assertFalse(result["metrics"]["S min_pov"]["pass_"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg/ffprobe")
    def test_final_frames_pass_without_png_mid_index(self):
        shutil.rmtree(self.run/"stills")
        proc,result=self.gate("--stage","final")
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertFalse(result["full_technical_pass"])
        self.assertIn("ACCEPT FRAMES: PASS",proc.stdout)
        self.assertEqual(result["metrics"]["G12 夜景可读"]["value"]["measured"],2)

    def test_final_missing_or_extra_frame_rejected(self):
        (self.run/"frames/SH02/0024.jpg").unlink()
        proc,result=self.gate("--stage","final")
        self.assertEqual(proc.returncode,2);self.assertFalse(result["full_technical_pass"])
        shutil.copy(self.run/"frames/SH02/0013.jpg",self.run/"frames/SH02/0024.jpg")
        shutil.copy(self.run/"frames/SH02/0013.jpg",self.run/"frames/SH02/9999.jpg")
        proc,_=self.gate("--stage","final");self.assertEqual(proc.returncode,2)

    @unittest.skipUnless(shutil.which("ffmpeg"),"requires ffmpeg")
    def test_actual_frozen_frames_fail_g13(self):
        for file in (self.run/"frames/SH01").glob("*.jpg"):
            Image.new("RGB",(128,96),(170,170,170)).save(file)
        proc,result=self.gate("--stage","final")
        self.assertEqual(proc.returncode,1,proc.stdout+proc.stderr)
        self.assertIn("SH01",result["metrics"]["G13 逐帧运动连续（含近重复/mpdecimate）"]["value"]["rendered"])

    def test_export_refuses_missing_shot_before_encoding(self):
        shutil.rmtree(self.run/"frames/SH02")
        proc=self.export();self.assertEqual(proc.returncode,3,proc.stdout+proc.stderr)
        self.assertFalse((self.run/"previs.mp4").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg/ffprobe")
    def test_export_and_final_actual_video_pass(self):
        proc=self.export();self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        video=self.run/"previs.mp4"
        probe=acceptance.probe_video(video)
        self.assertEqual(probe["frames"],24);self.assertTrue(probe["cfr24"])
        proc,result=self.gate("--stage","final","--video",str(video))
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertTrue(result["full_technical_pass"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg/ffprobe")
    def test_video_frame_mismatch_is_technical_error(self):
        video=self.run/"short.mp4"
        subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","color=white:size=128x96:rate=24","-frames:v","3",str(video)],check=True)
        proc,result=self.gate("--stage","final","--video",str(video))
        self.assertEqual(proc.returncode,2);self.assertFalse(result["full_technical_pass"])

    @unittest.skipUnless(shutil.which("ffmpeg"),"requires ffmpeg")
    def test_export_frame_mismatch_raises_nonzero_error(self):
        spec=importlib.util.spec_from_file_location("export_under_test",TOOLS/"export_edit.py")
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        argv=[str(TOOLS/"export_edit.py"),str(self.project),str(self.run),str(self.run/"previs.mp4")]
        with mock.patch.object(sys,"argv",argv),mock.patch.object(module,"probe_video",return_value=dict(frames=23,cfr24=True)),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(acceptance.EvidenceError):module.main()

    def test_each_existing_gate_still_rejects_quality_failure(self):
        import copy
        baseline=copy.deepcopy(self.report)
        cases={
            "G1":lambda r,l:r.update(entity_intersections=["intersection"]),
            "G2":lambda r,l:r.update(collisions=["collision"]),
            "G3":lambda r,l:r["shots"][0].update(cam_intersections={"first":"wall"}),
            "G4":lambda r,l:r["shots"][0].update(issues=["smooth: hard stop"]),
            "G5":lambda r,l:r["shots"][0].update(issues=["first: subject out of frame"]),
            "G6":lambda r,l:r["head_attach"]["hero"].update(fails=["detached"]),
            "G7":lambda r,l:l.update(flags=[dict(shot="SH01",code="emotional_beat_no_cu_pov",justified=False)]),
            "G8":lambda r,l:r.update(speed=[dict(ent="hero",verb="walk",kind="peak",measured_peak=2,expected=1,table_nominal=1)]),
            "G9":lambda r,l:r.update(action_window=["SH01 OUTSIDE"]),
            "G10":lambda r,l:(r["shots"][0].update(axis_side=1),r["shots"][1].update(axis_side=-1)),
            "G11":lambda r,l:l.update(unjustified=[dict(shot="SH01",code="test")]),
            "G13":lambda r,l:r["shots"][0].update(issues=["motion: frozen 9 frames"]),
        }
        for name,mutate in cases.items():
            with self.subTest(gate=name):
                self.report=copy.deepcopy(baseline)
                lint=dict(flags=[],unjustified=[],counts=dict(shots=2,pov=0,close=0,insert=0,reaction=0))
                mutate(self.report,lint);self.write_report();dump(self.project/"lint_report.json",lint)
                proc,result=self.gate()
                self.assertEqual(proc.returncode,1,proc.stdout+proc.stderr)
                metric=next(v for k,v in result["metrics"].items() if k.startswith(name+" "))
                self.assertFalse(metric["pass_"])

    def test_absent_head_samples_are_technical_error(self):
        self.report["head_attach"]={};self.write_report()
        proc,result=self.gate();self.assertEqual(proc.returncode,2);self.assertFalse(result["passed"])

    def test_proxy_mpdecimate_original_three_percent_boundary(self):
        self.report["g13_film"]["drop_ratio"]=.03;self.write_report()
        proc,_=self.gate();self.assertEqual(proc.returncode,0)
        self.report["g13_film"]["drop_ratio"]=.0301;self.write_report()
        proc,result=self.gate();self.assertEqual(proc.returncode,1)
        self.assertFalse(result["metrics"]["G13 逐帧运动连续（含近重复/mpdecimate）"]["pass_"])

    @unittest.skipUnless(shutil.which("ffmpeg"),"requires ffmpeg")
    def test_export_quality_failure_keeps_video_and_exit_two(self):
        for file in (self.run/"frames").glob("*/*.jpg"):
            Image.new("RGB",(128,96),(170,170,170)).save(file)
        proc=self.export();self.assertEqual(proc.returncode,2,proc.stdout+proc.stderr)
        self.assertTrue((self.run/"previs.mp4").is_file())
        measurement=json.loads((self.run/"export/mpdecimate.json").read_text())
        self.assertFalse(measurement["pass_"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg/ffprobe")
    def test_paths_with_spaces_and_apostrophe_export_and_accept(self):
        renamed=self.project.with_name("project's test")
        self.project.rename(renamed);self.project=renamed;self.run=renamed/"run"
        proc=self.export();self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        proc,result=self.gate("--stage","final","--video",str(self.run/"previs.mp4"))
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr);self.assertTrue(result["full_technical_pass"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg/ffprobe")
    def test_v2_motivated_hold_preserves_raw_and_uses_same_motion_scope(self):
        for file in (self.run/"frames/SH01").glob("*.jpg"):
            Image.new("RGB",(128,96),(170,170,170)).save(file)
        dp=json.loads((self.project/"dp.json").read_text())
        dp["shots"][0]["static_reason"]="Intentionally observe the resolved action before the cut."
        dump(self.project/"dp.json",dp);dump(self.project/"agent_contract.json",dict(version=2))
        proc=self.export();self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        m=json.loads((self.run/"export/mpdecimate.json").read_text())
        self.assertEqual(m["scope"],"non_declared_motion_shots");self.assertGreater(m["raw"]["drop_ratio"],.03)
        self.assertEqual(m["raw"]["frames"],24);self.assertEqual(m["frames"],12)
        proc,result=self.gate("--stage","final","--video",str(self.run/"previs.mp4"));self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertTrue(result['full_technical_pass'])

    def test_missing_first_still_is_not_complete_contact(self):
        (self.run/"stills/SH01_a.png").unlink()
        proc,result=self.gate();self.assertEqual(proc.returncode,2);self.assertFalse(result["passed"])

    def test_proxy_near_dup_evidence_fails_even_if_issues_empty(self):
        self.report["shots"][0]["g13_render"]["near_dup_runs"]=[[0,8]];self.write_report()
        proc,result=self.gate();self.assertEqual(proc.returncode,1)
        self.assertFalse(result["metrics"]["G13 逐帧运动连续（含近重复/mpdecimate）"]["pass_"])

    def test_proxy_frame_count_must_match_timing(self):
        self.report["shots"][0]["g13_render"]["frames"]=1;self.write_report()
        proc,result=self.gate();self.assertEqual(proc.returncode,2);self.assertFalse(result["passed"])

    def test_contact_ignores_export_manifest_video_requirement(self):
        export_dir=self.run/"export";export_dir.mkdir()
        dump(export_dir/"mpdecimate.json",dict(video_path=str(self.run/"missing.mp4"),pass_=True))
        proc,result=self.gate();self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertFalse(result["full_technical_pass"])
        self.assertFalse(result["coverage"]["video_checked"])


if __name__ == "__main__": unittest.main()
