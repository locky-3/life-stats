"""Application entry point. STUB — ws-core replaces it (keep `app` and `run`)."""

from __future__ import annotations

from fastapi import FastAPI

from statquest import __version__

app = FastAPI(title="Statquest", version=__version__)


def run() -> None:
    import uvicorn

    uvicorn.run("statquest.main:app", host="127.0.0.1", port=8000)
