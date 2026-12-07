from __future__ import annotations

import io
import json
import re
import uuid
from typing import Any

import httpx
import numpy as np
import pytest
from PIL import Image

from autorotate import config, model


def make_image(needs: int, size: tuple[int, int] = (120, 80)) -> Image.Image:
    """An 'upright' image has a red block top-left. Turn it counter-clockwise by `needs`
    so it needs a clockwise turn of `needs` to be upright again."""
    img = Image.new("RGB", size, (240, 240, 240))
    img.paste((220, 0, 0), (0, 0, 30, 20))
    return model.rotate_cw(img, (360 - needs) % 360)


def jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95)
    return buf.getvalue()


class StubClassifier:
    """Finds the red block: top-left = upright, bottom-left = needs 90 CW, etc."""

    provider = "stub"

    def predict(self, images):
        out = []
        for im in images:
            a = np.asarray(im.convert("RGB"), dtype=np.int16)
            h, w, _ = a.shape
            red = (a[..., 0] > 150) & (a[..., 1] < 80)
            ys, xs = np.nonzero(red)
            top, left = ys.mean() < h / 2, xs.mean() < w / 2
            cls = {(True, True): 0, (False, True): 1, (False, False): 2, (True, False): 3}[
                (top, left)
            ]
            p = np.full(4, 0.02, dtype=np.float32)
            p[cls] = 0.94
            out.append(p)
        return np.stack(out)


class FakeImmich:
    def __init__(self) -> None:
        self.assets: dict[str, dict[str, Any]] = {}
        self.images: dict[str, bytes] = {}
        self.albums: dict[str, list[str]] = {}
        self.calls: list[tuple[str, str]] = []
        self.version = {"major": 3, "minor": 4, "patch": 2}
        self.api_key = "test-key"

    def add(
        self,
        needs: int,
        *,
        edited: bool = False,
        make: str = "samsung",
        year: int = 2014,
        live: bool = False,
        panorama: bool = False,
    ) -> str:
        aid = str(uuid.uuid4())
        self.assets[aid] = {
            "id": aid,
            "type": "IMAGE",
            "originalFileName": "PXL_20240601.jpg",
            "fileCreatedAt": f"{year}-06-01T12:00:00.000Z",
            "isEdited": edited,
            "livePhotoVideoId": str(uuid.uuid4()) if live else None,
            "exifInfo": {
                "make": make,
                "model": "GT-I9300",
                "orientation": "1",
                "projectionType": "EQUIRECTANGULAR" if panorama else None,
            },
            "_edits": [{"id": str(uuid.uuid4()), "action": "crop", "parameters": {}}]
            if edited
            else [],
        }
        self.images[aid] = jpeg(make_image(needs))
        return aid

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") != self.api_key:
            return httpx.Response(401, json={"message": "Invalid API key"})
        path = request.url.path.removeprefix("/api")
        self.calls.append((request.method, path))
        if path == "/server/version":
            return httpx.Response(200, json=self.version)
        if path == "/search/metadata":
            body = json.loads(request.content)
            items = [a for a in self.assets.values()]
            if body.get("make"):
                items = [a for a in items if a["exifInfo"]["make"] == body["make"]]
            if body.get("takenBefore"):
                items = [a for a in items if a["fileCreatedAt"] < body["takenBefore"]]
            if body.get("takenAfter"):
                items = [a for a in items if a["fileCreatedAt"] >= body["takenAfter"]]
            # Like Immich v3.4: the deprecated flat fields page with `page`/`nextPage`
            # and can't be combined with `cursor`, which only the `filter` shape uses.
            if "cursor" in body:
                return httpx.Response(400, json={"message": "cursor needs the filter shape"})
            size = body.get("size", 250)
            pg = int(body.get("page") or 1)
            start = (pg - 1) * size
            page = items[start : start + size]
            nxt = str(pg + 1) if start + size < len(items) else None
            pub = [{k: v for k, v in a.items() if not k.startswith("_")} for a in page]
            return httpx.Response(
                200,
                json={
                    "assets": {
                        "items": pub,
                        "nextPage": nxt,
                        "nextCursor": None,
                        "count": len(pub),
                    },
                    "albums": {},
                },
            )
        m = re.fullmatch(r"/assets/([^/]+)/(thumbnail|edits)", path)
        if m:
            aid, what = m.groups()
            a = self.assets.get(aid)
            if a is None:
                return httpx.Response(404, json={"message": "Not found"})
            if what == "thumbnail":
                return httpx.Response(
                    200, content=self.images[aid], headers={"content-type": "image/jpeg"}
                )
            if request.method == "GET":
                return httpx.Response(200, json={"assetId": aid, "edits": a["_edits"]})
            if request.method == "PUT":
                # Same refusals as AssetService.editAsset in Immich v3.4.2
                if a.get("livePhotoVideoId"):
                    msg = "Editing live photos is not supported"
                    return httpx.Response(400, json={"message": msg})
                if a["exifInfo"].get("projectionType") == "EQUIRECTANGULAR":
                    msg = "Editing panorama images is not supported"
                    return httpx.Response(400, json={"message": msg})
                edits = json.loads(request.content)["edits"]
                a["_edits"] = [{"id": str(uuid.uuid4()), **e} for e in edits]
                a["isEdited"] = True
                return httpx.Response(200, json={"assetId": aid, "edits": a["_edits"]})
            if request.method == "DELETE":
                a["_edits"] = []
                a["isEdited"] = False
                return httpx.Response(204)
        if path == "/albums" and request.method == "POST":
            aid = str(uuid.uuid4())
            self.albums[aid] = []
            return httpx.Response(201, json={"id": aid})
        m = re.fullmatch(r"/albums/([^/]+)/assets", path)
        if m and request.method == "PUT":
            if m.group(1) not in self.albums:
                return httpx.Response(400, json={"message": "Not found or no album.read access"})
            ids = json.loads(request.content)["ids"]
            self.albums[m.group(1)].extend(ids)
            return httpx.Response(200, json=[{"id": i, "success": True} for i in ids])
        return httpx.Response(404, json={"message": f"no route {request.method} {path}"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    # Pretend the model is downloaded so scan doesn't hit Hugging Face.
    monkeypatch.setattr(model, "model_present", lambda: True)
    config.ensure_dirs()
    return config.DATA_DIR


@pytest.fixture
def fake() -> FakeImmich:
    return FakeImmich()


@pytest.fixture
def settings() -> config.Settings:
    return config.Settings(immich_url="https://immich.test", api_key="test-key")


@pytest.fixture
def stub_classifier(monkeypatch) -> StubClassifier:
    stub = StubClassifier()
    from autorotate import jobs

    monkeypatch.setattr(jobs, "default_classifier", lambda: stub)
    return stub
