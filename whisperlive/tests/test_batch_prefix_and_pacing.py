"""Unit tests for cross-stream fast-prefix batching, pass-rate limiting, and configurable max_sessions."""
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from whisper_live.backend.faster_whisper_backend import (
    ServeClientFasterWhisper,
    configured_fast_prefix,
)
from whisper_live.batch_inference import BatchInferenceWorker, BatchRequest
from whisper_live.fast_prefix import FastTextPrefix, PROTOCOL
from whisper_live.model_selection import MODELS, SharedModelSelection
from whisper_live.stable_prefix import BSC_MODEL


class BatchPrefixTests(unittest.TestCase):
    def test_turbo_is_registered_in_models_and_prefix_config(self):
        ids = [m["id"] for m in MODELS]
        self.assertIn("mobiuslabsgmbh/faster-whisper-large-v3-turbo", ids)
        # Preserve existing indices used by older tests
        self.assertEqual(MODELS[1]["id"], "Systran/faster-whisper-small")
        self.assertEqual(MODELS[2]["id"], BSC_MODEL)
        with patch.dict(os.environ, {"WHISPER_PREFIX_MODELS": "small,systran-large,bsc-large,turbo"}):
            self.assertTrue(configured_fast_prefix("mobiuslabsgmbh/faster-whisper-large-v3-turbo"))
            self.assertTrue(configured_fast_prefix("large-v3-turbo"))

    def test_max_sessions_in_model_selection_status(self):
        with tempfile.TemporaryDirectory() as td:
            mgr = SharedModelSelection(Path(td) / "sel.json", max_sessions=8)
            st = mgr.status()
            self.assertEqual(st["max_sessions"], 8)

    def test_batch_request_without_timestamps_multi_path(self):
        transcriber = MagicMock()
        transcriber.feature_extractor.sampling_rate = 16000
        transcriber.feature_extractor.return_value = np.zeros((80, 100), dtype=np.float32)
        transcriber.model.is_multilingual = True
        transcriber.max_length = 448
        transcriber.frames_per_second = 100
        transcriber.get_prompt.return_value = [50258, 50270, 50359, 50363]

        gen_res = SimpleNamespace(sequences_ids=[[10, 20]], scores=[-0.1], no_speech_prob=0.05)
        transcriber.model.generate.return_value = [gen_res, gen_res]

        worker = BatchInferenceWorker(transcriber, max_batch_size=4, batch_window_ms=10)
        self.assertEqual(worker.beam_size, 5)
        r1 = BatchRequest(audio=np.ones(16000, dtype=np.float32), language="ca", use_vad=False, without_timestamps=True)
        r2 = BatchRequest(audio=np.ones(16000, dtype=np.float32), language="ca", use_vad=False, without_timestamps=True)
        r1.features = np.zeros((80, 3000), dtype=np.float32)
        r1.speech_duration = 1.0
        r2.features = np.zeros((80, 3000), dtype=np.float32)
        r2.speech_duration = 1.0

        with patch("whisper_live.batch_inference.Tokenizer") as mock_tok_cls, \
             patch("whisper_live.batch_inference.get_suppressed_tokens", return_value=[]):
            tok = mock_tok_cls.return_value
            tok.decode.return_value = "Bon dia"
            worker._process_multi([r1, r2])

        self.assertIsNone(r1.error)
        self.assertIsNone(r2.error)
        self.assertEqual(len(r1.result), 1)
        self.assertEqual(r1.result[0].text, "Bon dia")
        self.assertEqual(len(r2.result), 1)
        self.assertEqual(r2.result[0].text, "Bon dia")
        # _split_segments_by_timestamps should not be called when without_timestamps=True
        transcriber._split_segments_by_timestamps.assert_not_called()
        for call in transcriber.get_prompt.call_args_list:
            self.assertTrue(call.kwargs["without_timestamps"])

    def test_fast_prefix_client_uses_batch_worker_when_batch_prefix_enabled(self):
        client = ServeClientFasterWhisper.__new__(ServeClientFasterWhisper)
        client.client_uid = "u1"
        client.websocket = MagicMock()
        client.language = "ca"
        client.task = "transcribe"
        client.initial_prompt = None
        client.use_vad = False
        client.vad_parameters = {"threshold": 0.5}
        client.word_timestamps = False
        client.hotwords = None
        client.model_size_or_path = BSC_MODEL
        client.stable_prefix = FastTextPrefix()
        client.batch_prefix = True
        client.transcriber = MagicMock()
        client.transcriber.feature_extractor.sampling_rate = 16000
        client.transcriber.feature_extractor.return_value = np.zeros((80, 100), dtype=np.float32)

        submitted = []

        class FakeWorker:
            def submit(self, req):
                submitted.append(req)
                req.result = [SimpleNamespace(text="Bon dia", no_speech_prob=0.05, avg_logprob=-0.1)]
                req.info = SimpleNamespace(duration_after_vad=1.0)
                req.future.set()

            def run_exclusive(self, fn):
                return fn()

        audio = np.zeros(16000, dtype=np.float32)
        with patch.object(ServeClientFasterWhisper, "BATCH_WORKER", FakeWorker()):
            res = client.transcribe_audio(audio)

        self.assertEqual(len(submitted), 1)
        self.assertTrue(submitted[0].without_timestamps)
        self.assertEqual(res[0].text, "Bon dia")
        self.assertEqual(client._fast_samples.shape, audio.shape)


if __name__ == "__main__":
    unittest.main()
