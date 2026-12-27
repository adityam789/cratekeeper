"""Turns a 30-second preview into a fixed-length vector with a pretrained music model.

The model is CLAP (Contrastive Language-Audio Pretraining), trained by LAION on music.
It is used as-is; nothing here trains or changes it. Songs that sound alike get
vectors that point the same way, which `model.py` uses to predict mood values and
genres from songs whose values are known.
"""

import shutil
import subprocess
from typing import Any, Protocol

import numpy as np

MODEL = "laion/larger_clap_music"
RATE = 48_000  # CLAP expects 48 kHz mono


class AudioError(Exception):
    """A preview could not be decoded or embedded."""


class AudioSetupError(AudioError):
    """ffmpeg or the audio packages are missing. Nothing can be embedded until fixed."""


def decode(data: bytes) -> np.ndarray:
    """MP3 bytes to float32 mono samples at 48 kHz, through ffmpeg."""
    if shutil.which("ffmpeg") is None:
        raise AudioSetupError("ffmpeg is needed for audio. Install it, e.g.: brew install ffmpeg")
    run = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "pipe:1",
        ],
        input=data,
        capture_output=True,
        timeout=60,
    )
    if run.returncode != 0 or not run.stdout:
        raise AudioError(f"Could not decode a preview: {run.stderr.decode()[:200]}")
    return np.frombuffer(run.stdout, dtype=np.float32)


class Embeds(Protocol):
    def embed(self, samples: np.ndarray) -> np.ndarray: ...


class Embedder:
    """Loads the model on first use: about 20 s and 800 MB the first time it downloads."""

    name = MODEL

    def __init__(self) -> None:
        self._model: Any = None
        self._processor: Any = None
        self._device = "cpu"

    def _load(self) -> None:
        try:
            import torch
            from transformers import ClapModel, ClapProcessor
        except ImportError as error:
            raise AudioSetupError(
                "Audio needs the extra packages. Run: uv sync --extra dataset"
            ) from error
        self._device = "mps" if torch.backends.mps.is_available() else "cpu"
        self._model = ClapModel.from_pretrained(MODEL).to(self._device).eval()
        self._processor = ClapProcessor.from_pretrained(MODEL)

    def embed(self, samples: np.ndarray) -> np.ndarray:
        import torch

        if self._model is None:
            self._load()
        inputs = self._processor(audio=[samples], sampling_rate=RATE, return_tensors="pt")
        with torch.no_grad():
            out = self._model.get_audio_features(
                **{k: v.to(self._device) for k, v in inputs.items()}
            )
        tensor = out if isinstance(out, torch.Tensor) else out.pooler_output
        vector: np.ndarray = tensor[0].float().cpu().numpy()
        return vector.astype(np.float32)
