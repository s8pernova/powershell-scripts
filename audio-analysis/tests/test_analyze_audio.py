"""Exercise real media processing and SDK transport without calling Google."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import math
import os
import struct
import tempfile
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from google import genai

import analyze_audio as app


@contextlib.contextmanager
def gemini_server(status=200, payload=None):
    """Serve contract-shaped responses and retain the actual HTTP requests."""
    calls = []
    if payload is None:
        payload = {
            "id": "interaction-test",
            "status": "completed",
            "model": app.DEFAULT_MODEL,
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {"type": "text", "text": "## Sound\nA bass-led groove with layered vocals."}
                    ],
                }
            ],
            "usage": {"total_input_tokens": 20, "total_output_tokens": 12},
        }

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(
                {
                    "path": self.path,
                    "body": json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                }
            )
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            # Optional access logs are replaced by the captured requests.
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@contextlib.contextmanager
def local_client(url):
    """Change only the endpoint while retaining production client settings."""
    constructor = genai.Client

    def bind_endpoint(**kwargs):
        kwargs["http_options"].base_url = url
        return constructor(**kwargs)

    with patch("analyze_audio.genai.Client", side_effect=bind_endpoint):
        with app.create_client("unit-test-key", 2) as client:
            yield client


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio-analysis-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env_path = self.root / ".env"
        env_patch = patch("analyze_audio.ENV_FILE", self.env_path)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.source = self.root / "space [clip].wav"
        with wave.open(str(self.source), "wb") as audio:
            audio.setnchannels(2)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            audio.writeframes(
                b"".join(
                    struct.pack(
                        "<hh",
                        int(8000 * math.sin(2 * math.pi * 440 * frame / 48000)),
                        int(8000 * math.sin(2 * math.pi * 660 * frame / 48000)),
                    )
                    for frame in range(96000)
                )
            )

    def prepared(self):
        return app.prepare_audio(
            self.source,
            self.root / "clip.mp3",
            start=0.5,
            duration=0.5,
        )

    def test_extracts_stereo_interval_without_touching_source(self):
        before = hashlib.sha256(self.source.read_bytes()).hexdigest()
        audio = self.prepared()
        probe = json.loads(
            app.run_media(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=channels:format=duration",
                    "-of",
                    "json",
                    str(audio.path),
                ]
            )
        )
        self.assertEqual(probe["streams"][0]["channels"], 2)
        self.assertAlmostEqual(float(probe["format"]["duration"]), 0.5, delta=0.06)
        self.assertEqual(before, hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertNotIn("path", audio.metadata())

    def test_start_outside_recording_rejected(self):
        with self.assertRaisesRegex(app.AnalysisError, "outside"):
            app.prepare_audio(self.source, self.root / "unused.mp3", start=3, duration=1)
        self.assertFalse((self.root / "unused.mp3").exists())

    def test_real_sdk_sends_audio_without_filename_or_stored_interaction(self):
        audio = self.prepared()
        with gemini_server() as (url, calls):
            with local_client(url) as client:
                result = app.request_analysis(
                    client,
                    audio,
                    question="Describe the vocals.",
                    model=app.DEFAULT_MODEL,
                    timeout_seconds=2,
                    max_output_tokens=1000,
                )
        self.assertEqual(len(calls), 1)
        self.assertIn("/interactions", calls[0]["path"])
        body = calls[0]["body"]
        self.assertFalse(body["store"])
        self.assertNotIn(str(self.source), json.dumps(body))
        self.assertEqual(body["input"][0]["content"][1]["mime_type"], "audio/mp3")
        self.assertEqual(
            base64.b64decode(body["input"][0]["content"][1]["data"]), audio.path.read_bytes()
        )
        self.assertIn("bass-led", result["analysis"])

    def test_auth_quota_and_service_errors_are_not_retried(self):
        audio = self.prepared()
        for status in (401, 403, 429, 503):
            with self.subTest(status=status):
                with gemini_server(
                    status, {"error": {"code": status, "message": "Test error"}}
                ) as (
                    url,
                    calls,
                ):
                    with local_client(url) as client:
                        with self.assertRaises(app._interactions.APIError):
                            app.request_analysis(
                                client,
                                audio,
                                question="Describe it.",
                                model=app.DEFAULT_MODEL,
                                timeout_seconds=2,
                                max_output_tokens=1000,
                            )
                self.assertEqual(len(calls), 1)

    def test_incomplete_output_is_rejected(self):
        audio = self.prepared()
        with gemini_server(
            payload={
                "id": "partial",
                "status": "incomplete",
                "model": app.DEFAULT_MODEL,
                "steps": [
                    {
                        "type": "model_output",
                        "content": [{"type": "text", "text": "Unfinished answer"}],
                    }
                ],
            }
        ) as (url, calls):
            with local_client(url) as client:
                with self.assertRaisesRegex(app.AnalysisError, "complete analysis"):
                    app.request_analysis(
                        client,
                        audio,
                        question="Describe it.",
                        model=app.DEFAULT_MODEL,
                        timeout_seconds=2,
                        max_output_tokens=1000,
                    )
        self.assertEqual(len(calls), 1)

    def test_missing_key_creates_no_reports(self):
        output = self.root / "reports"
        with (
            patch.dict(os.environ, {}, clear=True),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            code = app.main([str(self.source), "--output-dir", str(output)])
        self.assertEqual(code, 1)
        self.assertIn("GEMINI_API_KEY", err.getvalue())
        self.assertFalse(output.exists())

    def test_dry_run_constructs_no_api_client(self):
        with patch("analyze_audio.create_client", side_effect=AssertionError("Network forbidden")):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = app.main([str(self.source), "--dry-run", "--duration", "0.5"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["api_requests"], 0)

    def test_reports_preserve_provenance_and_refuse_overwrite(self):
        result = {
            "interaction_id": "test",
            "model": app.DEFAULT_MODEL,
            "status": "completed",
            "analysis": "A syncopated bass line.",
            "usage": {},
        }
        path = app.save_report(self.root, 1, self.prepared().metadata(), result)
        saved = json.loads(path.with_suffix(".json").read_text())
        self.assertEqual(saved["audio"]["start_seconds"], 0.5)
        self.assertNotIn("data", saved)
        with self.assertRaises(FileExistsError):
            app.save_report(self.root, 1, saved["audio"], result)

    def test_redacts_credentials(self):
        secret = "AIza" + "x" * 30
        self.assertEqual(app.redact(f"invalid {secret}", secret), "invalid [REDACTED]")

    def test_quoted_glob_and_duplicate_paths(self):
        self.assertEqual(
            app.collect_sources([str(self.root / "*.wav"), str(self.source)]),
            [self.source.resolve()],
        )

    def test_env_key_is_local_and_does_not_modify_environment(self):
        self.env_path.write_text("GEMINI_API_KEY=local-test-key\n", encoding="utf-8")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "global-test-key"}):
            self.assertEqual(app.read_api_key(), "local-test-key")
            self.assertEqual(os.environ["GEMINI_API_KEY"], "global-test-key")

    def test_missing_env_does_not_use_global_credentials(self):
        with patch.dict(
            os.environ, {"GEMINI_API_KEY": "global-key", "GOOGLE_API_KEY": "other-key"}
        ):
            with self.assertRaisesRegex(app.AnalysisError, "Create"):
                app.read_api_key()

    def test_env_supports_quotes_comments_and_windows_bom(self):
        self.env_path.write_text(
            '# Local key\nGEMINI_API_KEY="local-test-key" # comment\n',
            encoding="utf-8-sig",
        )
        self.assertEqual(app.read_api_key(), "local-test-key")

    def test_empty_env_key_rejected(self):
        self.env_path.write_text("GEMINI_API_KEY=\n", encoding="utf-8")
        with self.assertRaisesRegex(app.AnalysisError, "nonempty"):
            app.read_api_key()

    def test_time_formats(self):
        self.assertEqual(app.timestamp("1:02.5"), 62.5)
        self.assertEqual(app.timestamp("1:02:03"), 3723)


if __name__ == "__main__":
    unittest.main()
