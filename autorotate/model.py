"""Orientation model: download, preprocessing and inference.

Model: DuarteBarbosa/deep-image-orientation-detection (MIT), EfficientNetV2-S.
Preprocessing mirrors predict_onnx.py from that project.

Class meaning, checked against the training code: label k means the upright image was
turned with PIL's Transpose.ROTATE_{90k}, which is counter-clockwise. So class 1 needs a
90-degree clockwise correction. (The comment on config.ROTATIONS upstream says "90° CW";
the code says otherwise, and CLASS_MAP agrees with the code.) Immich's rotate edit uses
libvips rot90, which is clockwise, so class k maps straight onto Immich angle 90k.
"""

from __future__ import annotations

import hashlib
import io
import os
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

from . import config

MODEL_FILE = "orientation_model_v2_0.9882.onnx"
MODEL_URL = (
    "https://huggingface.co/DuarteBarbosa/deep-image-orientation-detection/resolve/main/"
    + MODEL_FILE
)
# Hugging Face LFS oid of the file, i.e. its sha256.
MODEL_SHA256 = "cffe911c1dff47fbfbbd90110aaab9c07134645c460d35b3ae8832079bea91ba"
MODEL_SIZE = 80_578_424

ANGLES = (0, 90, 180, 270)  # class index -> Immich clockwise angle
BATCH = 16

_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)

# Clockwise angle -> PIL transpose. PIL's ROTATE_90 is counter-clockwise.
_CW = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def model_path() -> Path:
    return config.DATA_DIR / MODEL_FILE


def model_present() -> bool:
    p = model_path()
    return p.exists() and p.stat().st_size == MODEL_SIZE


async def ensure_model(progress: Callable[[int, int], None] | None = None) -> Path:
    """Download the model once and check its sha256."""
    path = model_path()
    if path.exists():
        return path
    config.ensure_dirs()
    tmp = path.with_suffix(".part")
    h = hashlib.sha256()
    async with (
        httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(60.0)) as client,
        client.stream("GET", MODEL_URL) as resp,
    ):
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or MODEL_SIZE)
        done = 0
        with tmp.open("wb") as f:
            async for chunk in resp.aiter_bytes(1 << 20):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    if h.hexdigest() != MODEL_SHA256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Model-download heeft sha256 {h.hexdigest()}, verwacht {MODEL_SHA256}.")
    os.replace(tmp, path)
    return path


def load_image(data: bytes) -> Image.Image:
    """Decode to RGB; alpha goes onto white, as upstream does."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        if img.mode in ("RGB", "L"):
            return img.convert("RGB")
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba)
        return bg


def rotate_cw(img: Image.Image, angle: int) -> Image.Image:
    """Turn an image clockwise by angle, the way Immich's rotate edit does."""
    angle %= 360
    if angle == 0:
        return img
    return img.transpose(_CW[angle])


def preprocess(img: Image.Image) -> np.ndarray:
    """Resize 416x416 bilinear (no aspect), centre-crop 384, ImageNet normalisation."""
    img = img.convert("RGB").resize((416, 416), Image.Resampling.BILINEAR)
    img = img.crop((16, 16, 400, 400))
    arr = np.asarray(img, dtype=np.float32).transpose(2, 0, 1) / 255.0
    return (arr - _MEAN) / _STD


def softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


class Classifier:
    def __init__(self, path: Path | None = None, provider: str | None = None):
        import onnxruntime as ort

        path = path or model_path()
        available = ort.get_available_providers()
        wanted = provider or os.environ.get("AUTOROTATE_PROVIDER")
        # CPU by default: on an M-series Mac CoreML measured ~7x slower for this model.
        providers = [wanted] if wanted in available and wanted != "CPUExecutionProvider" else []
        providers.append("CPUExecutionProvider")
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), sess_options=opts, providers=providers)
        self.provider = self.session.get_providers()[0]
        self.input = self.session.get_inputs()[0].name

    def predict(self, images: Sequence[Image.Image]) -> np.ndarray:
        """Probabilities, shape (N, 4), columns in ANGLES order."""
        out = []
        for i in range(0, len(images), BATCH):
            x = np.stack([preprocess(im) for im in images[i : i + BATCH]])
            logits = self.session.run(None, {self.input: x})[0]
            out.append(softmax(logits))
        if not out:
            return np.zeros((0, 4), dtype=np.float32)
        return np.concatenate(out)


def classify(
    clf: Classifier, images: Sequence[Image.Image], threshold: float
) -> list[dict[str, float | int | None]]:
    """Score images and run the verification pass on candidates.

    A candidate is turned by its proposed correction and shown to the model again;
    verified means the model then calls it upright.
    """
    probs = clf.predict(images)
    results: list[dict[str, float | int | None]] = []
    cand_idx: list[int] = []
    for i, p in enumerate(probs):
        best_rot = int(np.argmax(p[1:])) + 1
        is_cand = float(p[best_rot]) >= threshold
        results.append(
            {
                "p0": float(p[0]),
                "p90": float(p[1]),
                "p180": float(p[2]),
                "p270": float(p[3]),
                "pred_angle": ANGLES[best_rot] if is_cand else ANGLES[int(np.argmax(p))],
                "candidate": is_cand,
                "verified": None,
            }
        )
        if is_cand:
            cand_idx.append(i)
    if cand_idx:
        fixed = [rotate_cw(images[i], int(results[i]["pred_angle"])) for i in cand_idx]
        check = clf.predict(fixed)
        for i, p in zip(cand_idx, check, strict=True):
            results[i]["verified"] = int(int(np.argmax(p)) == 0)
    return results
