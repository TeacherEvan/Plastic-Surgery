"""Behavioural tests for polish_surgical_media.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import jsonschema

ROOT = Path(__file__).resolve().parent.parent
POLISHER = ROOT / "scripts" / "polish_surgical_media.py"
ACTION_SCHEMA = ROOT / "schemas" / "video-polish-action.schema.json"

sys.path.insert(0, str(ROOT / "scripts"))
from polish_surgical_media import (  # noqa: E402
    _build_video_filter,
    _encode_video_atomic,
    immutable_fingerprint,
    repair_contrast_hex,
)
from preflight_video_polish import wcag_contrast_ratio  # noqa: E402


def _dirty_board() -> dict[str, Any]:
    return {
        "meta": {"title": "Dirty Board", "seed": 123},
        "format": {"width": 1080, "height": 1920, "fps": 30},
        "style": {"preset": "punchy_pop"},
        "scenes": [
            {
                "scene_id": "s1",
                "archetype": "mixed",
                "duration_sec": 2.5,
                "narration": "Immutable narration.",
                "words": [{"word": "Immutable", "start": 0.0, "end": 0.5}],
                "camera": {"zoom_start": 1.0, "zoom_end": 1.04, "easing": "linear"},
                "elements": [
                    {"type": "orb_pulse", "cx": 1500, "cy": 800, "radius": 50},
                    {"type": "hud_badge", "x": 10, "y": 10, "text": "TOP"},
                    {
                        "type": "image",
                        "src": "a.jpg",
                        "attribution": "CC0",
                        "attribution_y": 1850,
                    },
                ],
            },
            {
                "scene_id": "s2",
                "archetype": "doc_essay",
                "duration_sec": 2.5,
                "elements": [{"type": "background", "color": "#0B0E18"}],
            },
        ],
    }


class PolishSurgicalMediaTests(unittest.TestCase):
    def test_repair_contrast_hex_achieves_wcag_aa(self) -> None:
        fixed = repair_contrast_hex("#FF4D6D", "#FFF4D6", 4.5)
        self.assertGreaterEqual(wcag_contrast_ratio(fixed, "#FFF4D6"), 4.5)

    def test_refuses_in_place_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.json"
            p.write_text(json.dumps(_dirty_board()), encoding="utf-8")
            r = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "storyboard",
                    "--in",
                    str(p),
                    "--out",
                    str(p),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r.returncode, 2)

    def test_mode_a_storyboard_polish_and_immutable_sha(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "in.json"
            out = Path(td) / "out.json"
            rep = Path(td) / "report.json"
            raw = _dirty_board()
            inp.write_text(json.dumps(raw), encoding="utf-8")
            before_sha = immutable_fingerprint(raw)

            r = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "storyboard",
                    "--in",
                    str(inp),
                    "--out",
                    str(out),
                    "--look",
                    "preserve",
                    "--report",
                    str(rep),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(rep.read_text(encoding="utf-8"))
            schema = json.loads(ACTION_SCHEMA.read_text(encoding="utf-8"))
            jsonschema.validate(instance=report, schema=schema)
            self.assertTrue(report["immutable_verified"])
            self.assertEqual(report["immutable_sha256_before"], before_sha)
            self.assertEqual(report["immutable_sha256_after"], before_sha)
            self.assertEqual(report["after_score"], 100)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "ffmpeg/ffprobe required for Mode B video polish test",
    )
    def test_mode_b_video_polish_loudnorm_and_qc_frames(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.mp4"
            out = Path(td) / "polished.mp4"
            qc_dir = Path(td) / "qc"
            rep = Path(td) / "action.json"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=size=320x240:rate=30:duration=2",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=44100:duration=2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv444p",
                    "-c:a",
                    "aac",
                    "-ar",
                    "44100",
                    str(bad),
                ],
                check=True,
                capture_output=True,
            )
            r = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "video",
                    "--in",
                    str(bad),
                    "--out",
                    str(out),
                    "--look",
                    "cinematic_clean",
                    "--loudnorm",
                    "--qc-frames",
                    str(qc_dir),
                    "--report",
                    str(rep),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(rep.read_text(encoding="utf-8"))
            schema = json.loads(ACTION_SCHEMA.read_text(encoding="utf-8"))
            jsonschema.validate(instance=report, schema=schema)
            self.assertEqual(report["after_score"], 100)
            self.assertEqual(len(report["qc_frames"]), 6)
            for png in report["qc_frames"]:
                self.assertTrue(Path(png).is_file())

    def test_mode_a_preserves_camera_pan_base_dir_varies_easing_and_clamps_extras(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            local_mjs = Path(td) / "bad.mjs"
            local_mjs.write_text(
                "renderer.shadowMap.type = THREE.PCFSoftShadowMap;", encoding="utf-8"
            )
            board: dict[str, Any] = {
                "meta": {"title": "Extra", "seed": 7},
                "format": {"width": 1080, "height": 1920, "fps": 30},
                "style": {"preset": "tech_blueprint"},
                "scenes": [
                    {
                        "scene_id": f"s{i}",
                        "duration_sec": 2.5,
                        "camera": {
                            "zoom_start": 1.0,
                            "zoom_end": 1.0,
                            "pan_x": 0.45,
                            "pan_y": 0.55,
                            "easing": "ease_in_out_cubic",
                        },
                        "elements": [
                            {
                                "type": "system_architecture",
                                "nodes": [{"x": 1500, "y": -50}],
                                "reach_to": [1200, 2000],
                                "bar_top": -20,
                            }
                        ]
                        if i == 0
                        else [],
                    }
                    for i in range(4)
                ],
            }
            board["scenes"].append(
                {
                    "scene_id": "s3d",
                    "duration_sec": 2.0,
                    "backend": "threejs_3d",
                    "scene_spec": {"params": {"threejs_script": "bad.mjs"}},
                }
            )
            inp = Path(td) / "in.json"
            out = Path(td) / "out.json"
            rep = Path(td) / "rep.json"
            inp.write_text(json.dumps(board), encoding="utf-8")
            r = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "storyboard",
                    "--in",
                    str(inp),
                    "--out",
                    str(out),
                    "--report",
                    str(rep),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            polished = json.loads(out.read_text(encoding="utf-8"))
            report = json.loads(rep.read_text(encoding="utf-8"))
            # pan_x / pan_y preserved
            self.assertEqual(polished["scenes"][0]["camera"]["pan_x"], 0.45)
            self.assertEqual(polished["scenes"][0]["camera"]["pan_y"], 0.55)
            # Single easing varied across the 4 cameras
            eases = {polished["scenes"][i]["camera"]["easing"] for i in range(4)}
            self.assertGreater(len(eases), 1)
            # Extra coordinates clamped inside 1080x1920
            el = polished["scenes"][0]["elements"][0]
            self.assertEqual(el["nodes"][0], {"x": 1080.0, "y": 0.0})
            self.assertEqual(el["reach_to"], [1080.0, 1920.0])
            self.assertEqual(el["bar_top"], 0.0)
            # Relative threejs_script defect still seen during after_audit
            self.assertLess(report["after_score"], 100)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "ffmpeg/ffprobe required for Mode B cross-aspect & dry-run tests",
    )
    def test_mode_b_cross_aspect_qc_frames_missing_captions_and_dry_run_loudnorm(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src16x9.mp4"
            out = Path(td) / "out9x16.mp4"
            qc_dir = Path(td) / "qc"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=size=320x180:rate=30:duration=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=48000:duration=1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    str(src),
                ],
                check=True,
                capture_output=True,
            )
            r_cap = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "video",
                    "--in",
                    str(src),
                    "--out",
                    str(out),
                    "--captions",
                    str(Path(td) / "missing.srt"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_cap.returncode, 2)

            r_dry = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "video",
                    "--in",
                    str(src),
                    "--out",
                    str(out),
                    "--dry-run",
                    "--loudnorm",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
            dry_report = json.loads(r_dry.stdout)
            self.assertIn("loudnorm=", dry_report["commands"][0])

            r_qc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(POLISHER),
                    "video",
                    "--in",
                    str(src),
                    "--out",
                    str(out),
                    "--format",
                    "9:16",
                    "--qc-frames",
                    str(qc_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_qc.returncode, 0, r_qc.stdout + r_qc.stderr)
            qc_report = json.loads(r_qc.stdout)
            self.assertEqual(len(qc_report["qc_frames"]), 6)
            for png in qc_report["qc_frames"]:
                self.assertTrue(Path(png).is_file())

    def test_encode_video_atomic_cleans_up_temp_on_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "final.mp4"
            tmp = out.with_name(f".{out.stem}.tmp{out.suffix}")

            def _fake_timeout(
                cmd: list[str], **_kwargs: Any
            ) -> subprocess.CompletedProcess[str]:
                Path(cmd[-1]).write_bytes(b"partial")
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=300)

            with patch(
                "polish_surgical_media.subprocess.run", side_effect=_fake_timeout
            ):
                ok = _encode_video_atomic(["ffmpeg", "-i", "in.mp4", str(out)], out)
            self.assertFalse(ok)
            self.assertFalse(out.exists())
            self.assertFalse(tmp.exists())

    def test_subtitle_filter_handles_apostrophe_and_comma_path(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not on PATH")
        with tempfile.TemporaryDirectory() as td:
            caption_dir = Path(td) / "sub'test, weird"
            caption_dir.mkdir()
            srt = caption_dir / "captions.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8"
            )
            base = Path(td) / "base.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=320x240:d=2",
                    "-pix_fmt",
                    "yuv420p",
                    str(base),
                ],
                check=True,
            )
            vf = _build_video_filter("clean", None, "16:9", 30, srt)
            self.assertNotIn("subtitles='", vf)
            out = Path(td) / "out.mp4"
            res = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(base),
                    "-vf",
                    vf,
                    "-frames:v",
                    "5",
                    str(out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
