"""Live recordings use disposable storage and a local transcription stub."""

import tempfile
import unittest
import wave
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import recording_routes as recordings
from backend.database import connect_database


class RecordingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.get_db = partial(connect_database, root / "test.db", close_on_exit=True)
        app = FastAPI()
        recordings.register_recording_routes(app, self.get_db, Mock(), root)
        self.client = TestClient(app, client=("127.0.0.1", 50000))
        self.addCleanup(self.client.close)
        with patch.object(recordings.rasr, "asr_configured", return_value=True):
            self.id = self.client.post("/api/recordings/live/start", json={"title": "示例录音"}).json()["id"]
        self.url = f"/api/recordings/{self.id}"
        self.raw = root / "recordings" / f"{self.id}.raw"
        self.frame = b"\x01\x00" * (recordings.rasr.FRAME_BYTES // 2)

    def record_frame(self):
        def session(on_segment, on_error):
            async def feed(frame):
                on_segment({"text": "已转写", "start": 0, "end": 0.04, "definite": True})
            return Mock(feed=feed, finish=AsyncMock())

        with patch.object(recordings.rasr, "RTASRSession", session), \
                self.client.websocket_connect(f"/ws/recordings/live/{self.id}") as ws:
            ws.send_bytes(self.frame)
            ws.send_text("end")
            self.assertEqual(ws.receive_json()["type"], "segment")
            return ws.receive_json()

    def test_wav_failure_preserves_pcm_and_transcript_without_reporting_success(self):
        with patch.object(wave, "open", side_effect=OSError("private-path")), \
                patch.object(recordings, "_spawn_ai_processing") as process:
            message = self.record_frame()
        self.assertEqual(self.raw.read_bytes(), self.frame)
        self.assertEqual(message["type"], "error")
        self.assertNotIn("private-path", message["message"])
        process.assert_not_called()
        record = self.client.get(self.url).json()["recording"]
        self.assertEqual(record["segments"][0]["text"], "已转写")
        self.assertEqual(record["status"], "failed")
        self.assertFalse(record["audio_path"])
        self.assertEqual(self.client.get(self.url + "/audio").status_code, 404)
        self.assertEqual(self.client.post(self.url + "/transcribe").status_code, 404)
        self.assertEqual(self.client.get(self.url).json()["recording"]["segments"], record["segments"])
        with self.client.websocket_connect(f"/ws/recordings/live/{self.id}") as ws:
            self.assertEqual(ws.receive_json()["type"], "error")
        self.assertEqual(self.raw.read_bytes(), self.frame)
        self.assertEqual(self.client.delete(self.url).status_code, 200)
        self.assertFalse(self.raw.exists())

    def test_success_produces_playable_audio_before_cleaning_pcm(self):
        with patch.object(recordings, "_spawn_ai_processing") as process:
            self.assertEqual(self.record_frame()["type"], "done")
        process.assert_called_once_with(self.get_db, self.id)
        self.assertFalse(self.raw.exists())
        with wave.open(str(self.raw.with_suffix(".wav")), "rb") as audio:
            self.assertEqual(audio.readframes(audio.getnframes()), self.frame)

    def test_provider_failure_does_not_stop_local_audio(self):
        provider = Mock(feed=AsyncMock(side_effect=RuntimeError("private-url")), finish=AsyncMock())
        with patch.object(recordings.rasr, "RTASRSession", return_value=provider), \
                patch.object(recordings, "_spawn_ai_processing"), \
                self.client.websocket_connect(f"/ws/recordings/live/{self.id}") as ws:
            ws.send_bytes(self.frame)
            self.assertEqual(ws.receive_json()["type"], "error")
            ws.send_bytes(self.frame)
            ws.send_text("end")
            self.assertEqual(ws.receive_json()["type"], "done")
        provider.feed.assert_awaited_once()
        with wave.open(str(self.raw.with_suffix(".wav")), "rb") as audio:
            self.assertEqual(audio.readframes(audio.getnframes()), self.frame * 2)

    def test_temporary_connection_failure_retries_on_next_frame(self):
        provider = Mock(feed=AsyncMock(side_effect=[TimeoutError(), None, None]), finish=AsyncMock())
        next_frame = b"\x02\x00" * (len(self.frame) // 2)
        with patch.object(recordings.rasr, "RTASRSession", return_value=provider), \
                patch.object(recordings, "_spawn_ai_processing"), \
                self.client.websocket_connect(f"/ws/recordings/live/{self.id}") as ws:
            ws.send_bytes(self.frame)
            self.assertEqual(ws.receive_json()["type"], "status")
            ws.send_bytes(next_frame)
            ws.send_text("end")
            self.assertEqual(ws.receive_json()["type"], "done")
        self.assertEqual([c.args[0] for c in provider.feed.await_args_list],
                         [self.frame, self.frame, next_frame])

    def test_final_only_provider_does_not_lose_segments_without_definite_flag(self):
        def provider(on_segment, on_error):
            async def feed(frame):
                on_segment({"text": "临时", "start": 0, "end": 0.04, "definite": False})
                on_segment({"text": "最终", "start": 0.04, "end": 0.08})
            return Mock(feed=feed, finish=AsyncMock())

        with patch.object(recordings.rasr, "RTASRSession", provider), \
                patch.object(recordings, "_spawn_ai_processing"), \
                self.client.websocket_connect(f"/ws/recordings/live/{self.id}") as ws:
            ws.send_bytes(self.frame)
            ws.send_text("end")
            self.assertFalse(ws.receive_json()["definite"])
            self.assertTrue(ws.receive_json()["definite"])
            self.assertEqual(ws.receive_json()["segments_count"], 1)
        record = self.client.get(self.url).json()["recording"]
        self.assertEqual([s["text"] for s in record["segments"]], ["最终"])

    def test_failed_retranscription_keeps_previous_text_and_minutes(self):
        with patch.object(recordings, "_spawn_ai_processing"):
            self.record_frame()
        recordings._update_recording(self.get_db, self.id, status="completed",
                                     polished_text="原有规整稿", summary="原有纪要")
        for error in (TimeoutError(), None):
            provider = Mock(feed=AsyncMock(side_effect=error), finish=AsyncMock(), elapsed_ms=40)
            with patch.object(recordings.rasr, "RTASRSession", return_value=provider):
                self.assertEqual(self.client.post(self.url + "/transcribe").status_code, 200)
            record = self.client.get(self.url).json()["recording"]
            self.assertEqual(record["status"], "failed")
            self.assertEqual(record["segments"][0]["text"], "已转写")
            self.assertEqual(record["polished_text"], "原有规整稿")
            self.assertEqual(record["summary"], "原有纪要")

    def test_update_rejects_fields_outside_recording_workflow(self):
        with self.assertRaises(ValueError):
            recordings._update_recording(self.get_db, self.id, status="failed", created_at="changed")
        self.assertEqual(self.client.get(self.url).json()["recording"]["status"], "recording")

    def test_failed_wav_conversion_never_overwrites_uploaded_audio(self):
        def fail_conversion(source, destination):
            destination.write_bytes(b"partial")
            raise OSError("interrupted conversion")

        with patch.object(recordings.rasr, "asr_configured", return_value=True), \
                patch.object(recordings.rasr, "convert_audio_to_pcm16k", fail_conversion):
            response = self.client.post("/api/recordings", files={"file": ("sample.wav", self.frame)})
        rid = response.json()["id"]
        record = self.client.get(f"/api/recordings/{rid}").json()["recording"]
        self.assertEqual(record["status"], "failed")
        self.assertFalse(record["audio_path"])
        self.assertEqual([p.read_bytes() for p in self.raw.parent.glob(f"{rid}.*")], [self.frame])
