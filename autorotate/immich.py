"""Thin async client for the parts of the Immich API this tool uses (v3.4)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from .config import Settings


class ImmichError(RuntimeError):
    def __init__(self, status: int, message: str, path: str):
        super().__init__(f"Immich {status} on {path}: {message}")
        self.status = status
        self.message = message
        self.path = path


def _message(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:300] or resp.reason_phrase
    msg = body.get("message") if isinstance(body, dict) else None
    if isinstance(msg, list):
        msg = "; ".join(map(str, msg))
    return str(msg or body)[:300]


class Immich:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.client = httpx.AsyncClient(
            base_url=settings.api_base,
            headers={"x-api-key": settings.api_key, "Accept": "application/json"},
            timeout=httpx.Timeout(60.0, connect=10.0),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=16),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def __aenter__(self) -> Immich:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def _req(self, method: str, path: str, **kw: Any) -> httpx.Response:
        resp = await self.client.request(method, path, **kw)
        if resp.status_code >= 400:
            raise ImmichError(resp.status_code, _message(resp), path)
        return resp

    # --- server -------------------------------------------------------------

    async def version(self) -> dict[str, int]:
        return (await self._req("GET", "/server/version")).json()

    # --- search -------------------------------------------------------------

    @staticmethod
    def search_body(
        taken_before: str | None = None,
        taken_after: str | None = None,
        make: str | None = None,
        model: str | None = None,
        unknown_make: bool = False,
    ) -> dict[str, Any]:
        # type/takenBefore/make/model are deprecated since v3.2.0 in favour of `filter`
        # but still work in v3.4. Check /api/spec before moving to v4.
        body: dict[str, Any] = {"type": "IMAGE", "withExif": True, "size": 1000}
        if taken_before:
            body["takenBefore"] = taken_before
        if taken_after:
            body["takenAfter"] = taken_after
        if unknown_make:
            body["make"] = None
        elif make:
            body["make"] = make
        if model:
            body["model"] = model
        return body

    async def search(self, body: dict[str, Any]) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield pages of assets until Immich says there are no more.

        The flat search fields used here page with `page` / `nextPage` (Immich v3.4
        `searchMetadata`). Only the newer `filter` shape returns `nextCursor`, and the
        server rejects `cursor` combined with flat fields, so follow whichever the
        response carries.
        """
        body = dict(body)
        while True:
            data = (await self._req("POST", "/search/metadata", json=body)).json()
            assets = data.get("assets") or {}
            items = assets.get("items") or []
            if items:
                yield items
            if not items:
                return
            if assets.get("nextCursor"):
                body["cursor"] = assets["nextCursor"]
            elif assets.get("nextPage"):
                body["page"] = int(assets["nextPage"])
            else:
                return

    async def check_key(self) -> None:
        await self._req("POST", "/search/metadata", json={"type": "IMAGE", "size": 1})

    # --- assets -------------------------------------------------------------

    async def preview(self, asset_id: str) -> bytes:
        resp = await self._req(
            "GET",
            f"/assets/{asset_id}/thumbnail",
            params={"size": "preview"},
            headers={"Accept": "image/*"},
        )
        return resp.content

    async def get_edits(self, asset_id: str) -> list[dict[str, Any]]:
        data = (await self._req("GET", f"/assets/{asset_id}/edits")).json()
        return data.get("edits") or []

    async def rotate(self, asset_id: str, angle: int) -> dict[str, Any]:
        if angle not in (90, 180, 270):
            raise ValueError(f"angle must be 90, 180 or 270, not {angle}")
        body = {"edits": [{"action": "rotate", "parameters": {"angle": angle}}]}
        return (await self._req("PUT", f"/assets/{asset_id}/edits", json=body)).json()

    async def delete_edits(self, asset_id: str) -> None:
        await self._req("DELETE", f"/assets/{asset_id}/edits")

    # --- albums -------------------------------------------------------------

    async def create_album(self, name: str) -> str:
        data = (await self._req("POST", "/albums", json={"albumName": name})).json()
        return data["id"]

    async def add_to_album(self, album_id: str, ids: list[str]) -> list[dict[str, Any]]:
        resp = await self._req("PUT", f"/albums/{album_id}/assets", json={"ids": ids})
        return resp.json()


def edit_blocker(a: dict[str, Any]) -> str | None:
    """Why Immich will refuse to edit this image, or None.

    Mirrors the checks at the top of `AssetService.editAsset` in Immich v3.4.2: live
    photos (a linked motion video, which every Pixel motion photo has), panoramas
    (`isPanorama`: equirectangular projection or an .insp file), GIF and SVG.
    """
    if a.get("livePhotoVideoId"):
        return "live"
    name = (a.get("originalFileName") or "").lower()
    exif = a.get("exifInfo") or {}
    if exif.get("projectionType") == "EQUIRECTANGULAR" or name.endswith(".insp"):
        return "panorama"
    if name.endswith((".gif", ".svg")):
        return "format"
    return None


def blocker_from_error(message: str | None) -> str | None:
    """The same reasons, read back from the 400 that `PUT /assets/{id}/edits` returns.
    Covers assets scanned before the tool recorded blockers, and Immich changing state
    (a live photo linked after the scan)."""
    m = (message or "").lower()
    if "live photo" in m:
        return "live"
    if "panorama" in m:
        return "panorama"
    if "gif images" in m or "svg images" in m or "only images can be edited" in m:
        return "format"
    return None


def asset_meta(a: dict[str, Any]) -> dict[str, Any]:
    exif = a.get("exifInfo") or {}
    orient = exif.get("orientation")
    return {
        "id": a["id"],
        "taken_at": a.get("fileCreatedAt") or a.get("localDateTime"),
        "make": exif.get("make"),
        "model": exif.get("model"),
        "exif_orient": None if orient is None else str(orient),
        "is_edited": bool(a.get("isEdited")),
        "blocker": edit_blocker(a),
    }
