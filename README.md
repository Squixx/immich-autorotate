# immich-autorotate

Finds photos in Immich that are sideways or upside down, lets you review them in a local web page, and fixes them through Immich's non-destructive edit API. Nothing in Immich changes until you accept a photo and press Apply.

**Expect to review every candidate.** On my library (about 63,000 photos scanned, mostly from phones) roughly one photo in seven came out as a candidate, and only about half of the ones I reviewed were actually crooked: 302 accepted, 227 rejected. The tool finds them; you decide. See [Model](#model) for which photos fool it.

Runs on your own machine, next to a browser. Nothing is hosted, and the Immich API key stays in the local Python process.

> **Status:** works as of December 2026, against Immich v3.4.2. It was written to fix one photo library, and I may not maintain it. Immich's edit API is still Beta and the search fields it uses are deprecated, so a future Immich release can break it. The tool refuses to run on any Immich major other than 3 rather than guess. Issues and pull requests are welcome, but there is no promise of a reply. Fork it freely.

## Setup

```sh
uv sync
cp .env.example .env   # fill in IMMICH_URL and IMMICH_API_KEY
uv run autorotate web  # opens http://127.0.0.1:8765 with a one-time token
```

Create a dedicated API key in Immich (Account settings → API keys) with only:

| Permission | For |
|---|---|
| `asset.read` | search |
| `asset.view` | previews |
| `asset.edit.get`, `asset.edit.create`, `asset.edit.delete` | read, rotate, undo |
| `album.create`, `albumAsset.create` | the "Auto-rotated" album (optional; rename it with `AUTOROTATE_ALBUM`) |

The model (80.6 MB, sha256-pinned) downloads into `data/` on the first scan.

## Phase 0: check before trusting it

1. Rotation direction in Immich. Pick a photo without edits and run `uv run autorotate try-rotate <asset-id>`. It applies `angle: 90` and waits. The photo must have turned **clockwise** in the Immich web UI. Give Immich a moment and reload: the rotated preview is made by a background job (see [What a rotation does in Immich](#what-a-rotation-does-in-immich)). Press Enter and the edit is removed again.
2. The model on your own photos: `uv run autorotate predict ~/some/crooked/*.jpg ~/some/upright/*.jpg`. This runs locally and talks to no one.

If step 1 turns counter-clockwise, swap the 90/270 mapping in `autorotate/model.py` (`ANGLES`) before going further.

What the Immich v3.4.2 source says, so step 1 is a confirmation rather than a guess:

- `server/src/dtos/editing.dto.ts` only accepts `angle` 0, 90, 180 or 270. A −90 is rejected, so a counter-clockwise quarter turn is sent as 270.
- `asset-edit.repository.ts` stores `parameters` as jsonb exactly as posted. `PUT` deletes all existing edits first (`replaceAll`).
- `server/src/utils/transform.ts` builds the matrix from `rotate(-angle)` in `transformation-matrix`, and `media.repository.ts` hands its `a, b, c, d` to sharp's `affine` as `[[a, b], [c, d]]`, which is the transpose and so rotates by `+angle`. With y pointing down that is clockwise: at 90° a pixel on the right ends up at the bottom.
- The web editor sends the same values: `transform-manager.svelte.ts` normalises its rotation to 0–359 before saving.

## Using it

Everything happens in the browser. The CLI is a thin fallback over the same jobs.

1. **Scope**: *Count* counts photos per year and per camera. Tick years and one camera, then *Use selection for scan*.
2. **Scan**: classifies the previews and writes only to `data/state.db`. You can stop it and start again; it resumes where it was.
3. **Review**: one long list, most confident first, that loads more as you scroll. Each tile shows the original on the left and the photo after the proposed rotation on the right; *Size* switches between small, medium and large tiles. Enter (or *✓ Accept*) accepts the selected photo and X, Space (or *✗ Reject*) rejects it. Either one is saved straight away and the photo leaves the list. 1/2/3 set 90/180/270 clockwise before you accept. Backspace, Ctrl/⌘-Z or *↶ Undo* takes back the last choice and puts the photo back where it was. Z or a double-click opens the selected photo full-screen, original and result side by side at preview resolution; the same keys work there and move on to the next photo, ←/→ browse without deciding, and Esc closes the view.
4. **Apply**: rotates accepted photos with `PUT /assets/{id}/edits`, 20 at a time by default, and adds them to the "Auto-rotated" album. Check the first ones in Immich and in the phone app before doing the rest. Immich shows them straight only once its background job has made the new previews, which can lag behind a large apply.
5. **Applied**: undo per photo or all at once. Also lists photos that were skipped because they already had edits, with links to fix them by hand.
6. **Can't fix**: crooked photos that Immich refuses to edit. See below.

Reviewing and writing to Immich are separate steps. A decision in Review is only stored in `data/state.db`; nothing reaches Immich until you press the button on the Apply tab and confirm. Undo in Review works until the photo is applied; after that, use Undo on the Applied tab.

The UI is in English, or in Dutch when the browser prefers Dutch. The menu at the top right switches language and the browser remembers the choice. Translations live in `autorotate/web/static/i18n.js`; a missing key falls back to English.

| Command | Does | Writes to Immich? |
|---|---|---|
| `autorotate web [--no-browser] [--port N]` | web UI | via the page |
| `autorotate stats` | count per year and camera | no |
| `autorotate scan [--taken-after D] [--taken-before D] [--make M] [--model M] [--threshold T] [--rescan]` | classify | no |
| `autorotate apply [--limit N] [--dry-run] [--no-album]` | rotate accepted photos | yes |
| `autorotate undo --asset ID \| --all` | remove the rotation | yes |
| `autorotate predict FILES…` | model on local files (phase 0) | no |
| `autorotate try-rotate ID [--angle N]` | rotate one asset, wait, remove (phase 0) | yes, then reverted |

Only one job runs at a time (`data/run.lock`, shared between web and CLI). Ctrl-C in the CLI finishes the current batch and stops.

### What survives a restart

Everything lives in `data/`, so stopping the server, closing the laptop or rebooting loses nothing that was finished:

- **Scan results**: every photo's outcome (upright, candidate, skipped, error) goes to `data/state.db` after each batch of 64. A scan that dies mid-batch loses at most that batch. Start the scan again and it skips every photo already in the database, except ones that errored.
- **Review decisions**: each accept or reject is written the moment you make it. Rejected ones never come back, not even with *rescan*. The undo stack (the last 300 choices) is kept in the browser (localStorage), so a reload can still take one back.
- **Applied rotations** are recorded per photo right after Immich accepts them.
- **Model and previews**: the model and the cached candidate previews stay in `data/`, so a restart doesn't download them again.

What doesn't survive: the running job itself (it is marked *interrupted*; start it again), and the login token, which is new on every start. Use the URL `autorotate web` prints.

### What a rotation does in Immich

The tool never uploads or changes a file. Apply stores one edit, a rotation, on the existing asset in Immich's database (`PUT /assets/{id}/edits`). Then Immich:

- keeps the original file byte for byte, so its checksum and duplicate detection don't change;
- keeps one asset: no copy appears in the timeline;
- renders rotated versions of its own preview files (thumbnail, preview, full size), marked as edited, next to the ones it had;
- shows those rotated versions in the web UI, the app and shared links. A download still gives the original unless you ask for the edited version.

The rotated previews come from a job on Immich's editor queue, which handles one photo at a time. Until it reaches a photo, Immich keeps showing the old, crooked preview, while its editor already shows the photo straight. After applying a few thousand photos this can take a while; reload the photo later. Undo removes the edit, and Immich goes back to the original previews the same way.

The extra disk space is those rendered previews, about one extra JPEG at full resolution per rotated photo.

### Photos Immich won't edit

Immich v3.4.2 refuses edits on live photos (any photo with a linked motion video, which includes Pixel motion photos), panoramas, GIFs and SVGs (`AssetService.editAsset`). The Immich web editor goes through the same check, so there is no way around it from this side.

The scan records which photos are affected, using fields that are already in the search results. They still go through Review, tagged, because whether the photo is crooked at all is still your call. Accepting one moves it to the *Can't fix* tab instead of the Apply queue, with the angle you chose. Apply also moves a photo there when Immich answers 400 with one of those reasons (a motion video linked after the scan, or a database from an older version of this tool), so these photos never use up the apply limit or get retried.

For a live photo you can unlink the motion video in Immich: the photo becomes editable, and the clip turns into a separate video that is still sideways. Then press *Try again* on the tile and run Apply. *Not crooked* files it as rejected.

## Safety rules

- Assets that already have edits in Immich are never touched (`skipped_edited`). Apply checks again right before the PUT, because a PUT replaces all edits.
- Undo only deletes edits that are still exactly the single rotation this tool applied. If you added a crop afterwards, undo leaves it alone and says so.
- A rescan skips photos that are accepted, rejected, applied, undone or in *Can't fix*.
- Every job checks the Immich version first and refuses anything other than major 3. The edit API is Beta and the search fields used here (`type`, `takenBefore`, `make`, `model`) are deprecated since v3.2.0. Before a v4 upgrade, port `Immich.search_body` to the `filter` object from `/api/spec`.

The local page can change Immich, and any website you visit can send requests to 127.0.0.1. So the server binds to 127.0.0.1 only, rejects any `Host` other than `127.0.0.1:<port>` or `localhost:<port>`, needs the per-start token cookie (HttpOnly, SameSite=Strict), and requires an `X-Autorotate: 1` header on `/api/*` without serving CORS headers. A POST with a foreign `Origin` is rejected too. The API key never leaves the Python process.

## Model

[DuarteBarbosa/deep-image-orientation-detection](https://huggingface.co/DuarteBarbosa/deep-image-orientation-detection) (MIT), EfficientNetV2-S on 384×384 crops. Class *k* means the image needs a turn of 90·*k* degrees clockwise. That was checked against the training code: it rotates with PIL's `Transpose.ROTATE_90`, which is counter-clockwise. The `90° CW` comment on `ROTATIONS` in the upstream `config.py` is wrong.

Review shows the most confident candidates first. Confidence is not correctness: the model reads the layout of a scene, not text, so photos shot straight down (a table, a floor, a document, food) have no real up and can come out 90%+ sure and wrong. Turning such a photo four ways gives the same wrong answer every time, which is why an earlier "verified" pass (the model re-checking its own correction) was removed: it agreed with itself and proved nothing. Modern phones record orientation with a motion sensor, so most of their candidates will be rejects; review them anyway if you want the whole library checked once.

Inference runs on the CPU (about 45 ms per photo on an M-series Mac). CoreML measured roughly 7× slower for this model. Override with `AUTOROTATE_PROVIDER=CoreMLExecutionProvider`.

On 40 upright photos, each turned four ways, it scored 160/160. That test only uses clean photos with a known answer. On a real library, where almost everything is already upright, the candidates are where its mistakes collect: about half of mine were wrong (see the top of this page). Expect the most mistakes on photos shot from above (food, tables, documents, floors), sky, and old or low-resolution phone photos. Review is sorted most confident first, so expect more wrong ones further down the list.

## Development

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

The tests run scan, apply, undo and the web server's security checks against a fake Immich (`tests/conftest.py`) and a stub classifier. They don't need the model or a server.

## License

MIT, see [LICENSE](LICENSE). The model it downloads is MIT too, from its own author.
