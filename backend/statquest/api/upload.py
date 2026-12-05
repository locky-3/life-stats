"""Stream a multipart file directly into a temporary file."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import IO

from anyio import CancelScope, to_thread
from fastapi import HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.requests import ClientDisconnect

from statquest.contracts import PushPayload

MIB = 1024 * 1024
MAX_MULTIPART_OVERHEAD = 64 * 1024
MAX_FILENAME_LENGTH = 255


def payload_headers(request: Request) -> dict[str, str]:
    return {name: value for name, value in request.headers.items() if name not in {"authorization", "cookie"}}


class UploadPart:
    def __init__(self, target: IO[bytes], limit: int, boundary: bytes) -> None:
        self.target = target
        self.limit = limit
        self.size = 0
        self.header_size = 0
        self.header_name = bytearray()
        self.header_value = bytearray()
        self.headers: dict[bytes, bytes] = {}
        self.filename: str | None = None
        self.complete = False
        self.parser = MultipartParser(
            boundary,
            {
                "on_part_begin": self.part_begin,
                "on_header_field": self.read_header_name,
                "on_header_value": self.read_header_value,
                "on_header_end": self.store_header,
                "on_headers_finished": self.finish_headers,
                "on_part_data": self.write_file,
                "on_end": self.finish,
            },
        )

    def part_begin(self) -> None:
        if self.filename is not None:
            raise HTTPException(400, "Expected one multipart file field")

    def read_header_name(self, data: bytes, start: int, end: int) -> None:
        self.append_header(self.header_name, data, start, end)

    def read_header_value(self, data: bytes, start: int, end: int) -> None:
        self.append_header(self.header_value, data, start, end)

    def append_header(self, buffer: bytearray, data: bytes, start: int, end: int) -> None:
        self.header_size += end - start
        if self.header_size > MAX_MULTIPART_OVERHEAD:
            raise HTTPException(400, "Multipart headers are too large")
        buffer.extend(data[start:end])

    def store_header(self) -> None:
        self.headers[bytes(self.header_name).lower()] = bytes(self.header_value)
        self.header_name.clear()
        self.header_value.clear()

    def finish_headers(self) -> None:
        disposition, options = parse_options_header(self.headers.get(b"content-disposition"))
        filename = options.get(b"filename")
        if disposition != b"form-data" or options.get(b"name") != b"file" or not filename:
            raise HTTPException(400, "Expected a multipart file field named file")
        name = filename.decode("utf-8", errors="replace").replace("\\", "/").rsplit("/", 1)[-1]
        if not name or name in {".", ".."} or "\0" in name:
            raise HTTPException(400, "Invalid upload filename")
        if len(name) > MAX_FILENAME_LENGTH:
            suffix = PurePosixPath(name).suffix
            # Keep the extension when possible so connectors can identify the upload format.
            if len(suffix) >= MAX_FILENAME_LENGTH:
                suffix = ""
            name = name[: MAX_FILENAME_LENGTH - len(suffix)] + suffix
        self.filename = name

    def write_file(self, data: bytes, start: int, end: int) -> None:
        self.size += end - start
        if self.size > self.limit:
            raise HTTPException(413, "Upload exceeds the configured file size limit")
        self.target.write(memoryview(data)[start:end])

    def finish(self) -> None:
        self.complete = True


@asynccontextmanager
async def read_upload(request: Request, tmp_dir: Path, limit: int) -> AsyncIterator[PushPayload]:
    content_type, options = parse_options_header(request.headers.get("content-type"))
    boundary = options.get(b"boundary")
    if content_type != b"multipart/form-data" or not boundary or len(boundary) > 70:
        raise HTTPException(400, "Expected multipart/form-data with a boundary")

    await to_thread.run_sync(lambda: tmp_dir.mkdir(parents=True, exist_ok=True))
    with NamedTemporaryFile(dir=tmp_dir, prefix="import-", delete=False) as target:
        path = Path(target.name)
        try:
            part = UploadPart(target.file, limit, boundary)
            received = 0
            try:
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > limit + MAX_MULTIPART_OVERHEAD:
                        raise HTTPException(413, "Upload exceeds the configured file size limit")
                    await to_thread.run_sync(part.parser.write, chunk)
                await to_thread.run_sync(part.parser.finalize)
            except (ClientDisconnect, MultipartParseError):
                raise HTTPException(400, "Invalid or incomplete multipart upload") from None
            if not part.complete or part.filename is None:
                raise HTTPException(400, "Invalid or incomplete multipart upload")
            await to_thread.run_sync(target.close)
            yield PushPayload(
                content_type=part.headers.get(b"content-type", b"application/octet-stream").decode("latin-1"),
                headers=payload_headers(request),
                file_path=path,
                filename=part.filename,
            )
        finally:
            with CancelScope(shield=True):
                await to_thread.run_sync(lambda: path.unlink(missing_ok=True))
