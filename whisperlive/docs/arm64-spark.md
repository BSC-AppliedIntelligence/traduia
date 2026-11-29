# Multi-arch GPU image (amd64 + arm64 / DGX Spark)

`docker/Dockerfile.gpu.spark.ct2-source` builds the GPU image for both `linux/amd64` and `linux/arm64`. On amd64 it uses
the official CTranslate2 wheel from PyPI (CUDA 12, includes Ada and Blackwell); on arm64 it compiles CTranslate2 from
source (reasons below). The upstream `docker/Dockerfile.gpu` stays amd64-only.

Build each architecture natively (compiling CUDA code under QEMU emulation would take many hours), push both, then join
them under one tag:

```bash
# on an amd64 host and on an arm64 host respectively
docker build -f docker/Dockerfile.gpu.spark.ct2-source -t $IMAGE:$TAG-amd64 . && docker push $IMAGE:$TAG-amd64
docker build -f docker/Dockerfile.gpu.spark.ct2-source -t $IMAGE:$TAG-arm64 . && docker push $IMAGE:$TAG-arm64
# anywhere
docker buildx imagetools create -t $IMAGE:$TAG $IMAGE:$TAG-amd64 $IMAGE:$TAG-arm64
```

```bash
docker build -f docker/Dockerfile.gpu.spark.ct2-source -t whisperlive:arm64 .
docker run --rm --gpus all whisperlive:arm64 python scripts/gpu_smoke_test.py   # checks GPU, compute types, a transcription
```

## Why the build looks like this

| Problem | Cause | What the Dockerfile does |
| --- | --- | --- |
| `This CTranslate2 package was not compiled with CUDA support` | The aarch64 CTranslate2 wheels on PyPI are CPU-only | Builds CTranslate2 from source with CUDA and cuDNN |
| Source build runs but there are no Blackwell kernels (`no kernel image`, or the GPU is not used) | Before CTranslate2 4.9 the architectures came from CMake's deprecated FindCUDA, which drops two-digit majors (10.x, 12.x) | CTranslate2 **4.9.1** (native CMake CUDA support) with an explicit `CUDA_ARCHITECTURES`; the build fails if `libctranslate2.so` has no `sm_120`/`sm_121` code |
| `sm_121` unknown to the compiler | The GB10 is compute capability 12.1; nvcc supports it from CUDA 12.9 | CUDA **12.9.1** base images |
| CTranslate2 4.9 needs CMake 3.24 | Ubuntu 22.04 ships 3.22 | CMake from pip in the build stage |
| CPU-only torch on arm64 | The default aarch64 torch wheel has no CUDA | torch from the PyTorch `cu128` index; checked at build time |

CUDA 13: the Spark's driver is CUDA 13, which runs CUDA 12 containers. CTranslate2 does not build against CUDA 13 yet, so
stay on CUDA 12.9.

## Build arguments

| Argument | Default | Notes |
| --- | --- | --- |
| `CUDA_ARCHITECTURES` | `120-real;121` (arm64 only) | CMake syntax (`-real` = no PTX). Add `90-real` (GH200), `87-real` (Jetson Orin), `100-real` (GB200), `86-real;89-real` (Ampere/Ada) as needed; each one lengthens the compile |
| `BUILD_JOBS` | `6` | parallel nvcc jobs; each can use several GB of RAM. On shared machines keep it low |
| `REQUIREMENTS`, `INSTALL_TORCH` | `requirements/server-faster-whisper.txt`, `false` | slim image (faster_whisper only). Full image: `requirements/server-full.txt` and `true` (adds diarization, translation backend, OpenVINO; CUDA torch) |
| `CTRANSLATE2_VERSION` | `v4.9.1` | 4.9.0 or later is required for Blackwell |
| `CUDA_VERSION` | `12.9.1` | must be ≥ 12.9 for `sm_121` |

## Known issue

On aarch64 with CUDA, CTranslate2 leaks about 7 KB of host memory per inference ([OpenNMT/CTranslate2#2088](https://github.com/OpenNMT/CTranslate2/issues/2088));
for continuous streaming that is on the order of 100 MB a day. It is not specific to this image. Restart the service
periodically if memory use matters.

## Published images

`ghcr.io/bsc-appliedintelligence/traduia/whisperlive:<release>` (same as `<release>-slim`) and `<release>-full`, both
multi-arch. The full image pins torch/torchaudio/torchvision from the CUDA index (a PyPI torchvision next to a CUDA torch
breaks `transformers` imports) and adds `pyannote.audio` for diarization. pyannote may warn that `torchcodec` is not
usable: it only needs it to decode files, and WhisperLive passes in-memory waveforms.
