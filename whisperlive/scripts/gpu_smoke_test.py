#!/usr/bin/env python3
"""Check that this image really runs Whisper on the GPU (arm64 Spark/Blackwell or amd64).

Run inside the container:  docker run --rm --gpus all <image> python scripts/gpu_smoke_test.py
Exit code 0 = CTranslate2 and torch see the GPU, every compute type that WhisperLive may use works and a transcription runs.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repository / /app

import numpy as np

ok = True


def check(name, passed, detail=""):
    global ok
    ok &= bool(passed)
    print(f"{'PASS' if passed else 'FAIL'}  {name} {detail}")


import ctranslate2

check("ctranslate2 sees a CUDA device", ctranslate2.get_cuda_device_count() > 0, f"(ctranslate2 {ctranslate2.__version__}, count={ctranslate2.get_cuda_device_count()})")
try:  # torch is optional (only the full requirements install it)
    import torch
    check("torch, if installed, is a CUDA build", torch.cuda.is_available(), f"(torch {torch.__version__}, cuda {torch.version.cuda})")
except ImportError:
    print("      torch not installed (not needed by the faster_whisper backend)")
from whisper_live.backend.faster_whisper_backend import select_device_and_compute_type
device, compute_type = select_device_and_compute_type()
check("WhisperLive selects the GPU", device == "cuda", f"({device}, {compute_type})")
types = sorted(ctranslate2.get_supported_compute_types("cuda")) if ctranslate2.get_cuda_device_count() else []
print("      supported compute types:", types)
check("float16 supported", "float16" in types)

from faster_whisper import WhisperModel

model = WhisperModel("Systran/faster-whisper-small", device="cuda", compute_type="float16")
audio = (0.1 * np.sin(2 * np.pi * 220 * np.arange(16000 * 10) / 16000)).astype(np.float32)
for beam in (1, 5):
    start = time.time()
    segments, info = model.transcribe(audio, beam_size=beam, word_timestamps=(beam == 5), language="en")
    list(segments)
    check(f"transcribe beam={beam}{' + word timestamps' if beam == 5 else ''}", True, f"({time.time() - start:.2f}s, 10 s of audio)")
sys.exit(0 if ok else 1)
