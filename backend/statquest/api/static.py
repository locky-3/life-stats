"""Serve the built SPA, keeping all file responses inside the static root."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse


def mount_spa(app: FastAPI, directory: Path) -> None:
    root = directory.resolve()

    def resolve(path: str) -> Path:
        try:
            candidate = (root / path).resolve()
            candidate.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(404, "Not found") from None
        return candidate

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def static(path: str) -> FileResponse:
        if path.split("/", 1)[0] == "api" or ".." in path.split("/") or "\\" in path:
            raise HTTPException(404, "Not found")
        candidate = resolve(path)
        if not candidate.is_file():
            candidate = resolve("index.html")
        if not candidate.is_file():
            raise HTTPException(404, "Not found")
        return FileResponse(candidate)
