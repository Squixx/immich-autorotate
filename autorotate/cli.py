"""Thin CLI over jobs.py. `autorotate web` is the normal way in; review only exists there."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
import time
from pathlib import Path
from typing import Annotated

import typer

from . import config, db, jobs, model

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _settings() -> config.Settings:
    try:
        return config.load_settings()
    except config.ConfigError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(2) from None


def _fmt_eta(s: float | None) -> str:
    if s is None:
        return ""
    s = int(s)
    return f" ETA {s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _run(kind: str, params: dict) -> dict:
    settings = _settings()
    jobs.recover()
    job = jobs.Job(kind, params, source="cli")
    try:
        job.claim()
    except jobs.JobBusy as e:
        typer.secho(
            f"{e} (run {e.holder.get('run_id')}, {e.holder.get('source')})", fg="red", err=True
        )
        raise typer.Exit(1) from None

    async def main() -> dict:
        loop = asyncio.get_running_loop()
        hits = 0

        def on_sigint() -> None:
            nonlocal hits
            hits += 1
            if hits == 1:
                typer.echo("\nStoppen na de lopende batch... (nog een keer Ctrl-C = hard)")
                job.request_stop()
            else:
                sys.exit(130)

        loop.add_signal_handler(signal.SIGINT, on_sigint)
        task = asyncio.create_task(jobs.execute(job, settings))
        tty = sys.stderr.isatty()
        last = ""
        while not task.done():
            await asyncio.sleep(0.5)
            p = job.progress()
            total = f"/{p['total']}" if p["total"] else ""
            extra = f" kandidaten {p['candidates']}" if kind == "scan" else ""
            errs = f" fouten {p['error_count']}" if p["error_count"] else ""
            line = (
                f"{p['phase']}: {p['processed']}{total}{extra}{errs}"
                f"{_fmt_eta(p['eta_seconds'])} {p['detail']}"
            )
            if tty:
                sys.stderr.write("\r\033[K" + line)
            elif line != last and int(time.time()) % 10 == 0:
                sys.stderr.write(line + "\n")
            last = line
        if tty:
            sys.stderr.write("\n")
        return await task

    result = asyncio.run(main())
    status = job.status
    colour = {"done": "green", "stopped": "yellow"}.get(status, "red")
    typer.secho(f"Run {job.run_id}: {status}", fg=colour)
    if status == "failed":
        typer.secho(result.get("error", ""), fg="red", err=True)
        raise typer.Exit(1)
    return result


@app.callback()
def _main(verbose: Annotated[bool, typer.Option("-v", "--verbose")] = False) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
    )


@app.command()
def web(
    port: Annotated[int, typer.Option()] = config.DEFAULT_PORT,
    no_browser: Annotated[bool, typer.Option("--no-browser")] = False,
) -> None:
    """Start the web UI on 127.0.0.1 and open it in the browser."""
    from .web.server import serve

    _settings()
    serve(port=port, open_browser=not no_browser)


@app.command()
def stats() -> None:
    """Count photos per year and per camera (same job as the Scope tab)."""
    r = _run("stats", {})
    typer.echo(f"\n{r['total']} foto's\n\nJaar      aantal  gescand")
    for y in r["years"]:
        typer.echo(f"{y['year']:<8} {y['count']:>7} {y['scanned']:>8}")
    typer.echo("\nMerk / model                              aantal  gescand")
    for c in r["cameras"]:
        name = f"{c['make'] or '(onbekend)'} / {c['model'] or '(onbekend)'}"
        typer.echo(f"{name[:40]:<40} {c['count']:>7} {c['scanned']:>8}")


@app.command()
def scan(
    taken_before: Annotated[str | None, typer.Option(help="ISO date, e.g. 2018-01-01")] = None,
    taken_after: Annotated[str | None, typer.Option(help="ISO date, e.g. 2015-01-01")] = None,
    make: Annotated[str | None, typer.Option()] = None,
    model_: Annotated[str | None, typer.Option("--model")] = None,
    threshold: Annotated[float, typer.Option()] = config.DEFAULT_THRESHOLD,
    rescan: Annotated[bool, typer.Option("--rescan")] = False,
) -> None:
    """Classify photos. Writes only to the local database."""
    params = {
        "taken_before": _iso(taken_before),
        "taken_after": _iso(taken_after),
        "make": make,
        "model": model_,
        "threshold": threshold,
        "rescan": rescan,
    }
    r = _run("scan", params)
    typer.echo(
        f"{r.get('found', 0)} gevonden, {r.get('scanned', 0)} gescand, "
        f"{r.get('candidates', 0)} nieuwe kandidaten, "
        f"{r.get('skipped_edited', 0)} overgeslagen (al bewerkt), {r.get('errors', 0)} fouten."
    )
    typer.echo("Beoordelen gaat in de browser: autorotate web")


@app.command()
def apply(
    limit: Annotated[int, typer.Option()] = config.DEFAULT_APPLY_LIMIT,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    album: Annotated[bool, typer.Option("--album/--no-album")] = True,
) -> None:
    """Rotate accepted photos in Immich via the edit API."""
    settings = _settings()
    if dry_run:
        conn = db.connect()
        rows = db.assets_with_status(conn, "accepted", limit=limit)
        for r in rows:
            typer.echo(f"{r['id']}  {r['final_angle']:>3}°  {settings.photo_url(r['id'])}")
        typer.echo(f"{len(rows)} foto's zouden gedraaid worden.")
        return
    r = _run("apply", {"limit": limit, "album": album})
    for aid in r.get("applied", []):
        typer.echo(settings.photo_url(aid))
    typer.echo(
        f"{len(r.get('applied', []))} gedraaid, "
        f"{len(r.get('skipped_edited', []))} overgeslagen, {r.get('errors', 0)} fouten."
    )


@app.command()
def undo(
    asset: Annotated[str | None, typer.Option(help="Asset id")] = None,
    all_: Annotated[bool, typer.Option("--all")] = False,
) -> None:
    """Remove the rotation again (DELETE /assets/{id}/edits)."""
    if bool(asset) == all_:
        typer.secho("Geef precies één van --asset of --all.", fg="red", err=True)
        raise typer.Exit(2)
    r = _run("undo", {"asset": asset} if asset else {"all": True})
    typer.echo(
        f"{len(r.get('undone', []))} teruggedraaid, "
        f"{len(r.get('kept', []))} niet aangeraakt, {r.get('errors', 0)} fouten."
    )


@app.command()
def predict(files: list[Path]) -> None:
    """Fase 0: run the model on local image files. Talks to nobody."""
    asyncio.run(model.ensure_model())
    clf = model.Classifier()
    for f in files:
        img = model.load_image(f.read_bytes())
        r = model.classify(clf, [img], config.DEFAULT_THRESHOLD)[0]
        verdict = f"draai {r['pred_angle']}° rechtsom" if r["candidate"] else "staat goed"
        ok = " (verified)" if r["verified"] else ""
        typer.echo(
            f"{f.name}: {verdict}{ok}  p0={r['p0']:.2f} p90={r['p90']:.2f} "
            f"p180={r['p180']:.2f} p270={r['p270']:.2f}"
        )


@app.command("try-rotate")
def try_rotate(asset: str, angle: int = 90) -> None:
    """Fase 0: rotate one asset in Immich, wait, then remove the edit again."""
    from .immich import Immich

    settings = _settings()

    async def main() -> None:
        async with Immich(settings) as imm:
            if await imm.get_edits(asset):
                typer.secho("Dit asset heeft al edits; kies een ander.", fg="red", err=True)
                raise typer.Exit(1)
            await imm.rotate(asset, angle)
            typer.echo(f"Gedraaid met angle={angle}. Kijk: {settings.photo_url(asset)}")
            await asyncio.to_thread(input, "Enter om de edit weer te verwijderen... ")
            await imm.delete_edits(asset)
            left = await imm.get_edits(asset)
            typer.echo("Edit verwijderd." if not left else f"Nog edits over: {left}")

    asyncio.run(main())


def _iso(d: str | None) -> str | None:
    if not d:
        return None
    return d if "T" in d else f"{d}T00:00:00.000Z"


if __name__ == "__main__":
    app()
