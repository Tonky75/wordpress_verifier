import hashlib
import zlib
from collections.abc import Callable
from datetime import datetime, timezone

CHUNK_SIZE = 1024 * 1024
SFTP_READ_WINDOW_SIZE = 4 * 1024 * 1024
SFTP_MAX_CONCURRENT_REQUESTS = 64


def _digest_result(sha, crc, size):
    return size, sha.hexdigest(), f"{crc & 0xffffffff:08x}"

def digest_stream(stream, check_cancelled: Callable[[], None] | None = None):
    sha = hashlib.sha256()
    crc = 0
    size = 0
    while True:
        if check_cancelled is not None:
            check_cancelled()
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        sha.update(chunk)
        crc = zlib.crc32(chunk, crc)
        size += len(chunk)
    return _digest_result(sha, crc, size)


def digest_sftp_stream(
    stream,
    file_size: int,
    check_cancelled: Callable[[], None] | None = None,
    max_concurrent_requests: int = SFTP_MAX_CONCURRENT_REQUESTS,
):
    sha = hashlib.sha256()
    crc = 0
    size = 0
    offset = 0

    while offset < file_size:
        if check_cancelled is not None:
            check_cancelled()
        window_size = min(SFTP_READ_WINDOW_SIZE, file_size - offset)
        window_end = offset + window_size
        for chunk in stream.readv(
            [(offset, window_size)],
            max_concurrent_prefetch_requests=max_concurrent_requests,
        ):
            if check_cancelled is not None:
                check_cancelled()
            if not chunk:
                break
            sha.update(chunk)
            crc = zlib.crc32(chunk, crc)
            size += len(chunk)
            offset += len(chunk)
        if offset < window_end:
            break

    while True:
        if check_cancelled is not None:
            check_cancelled()
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        sha.update(chunk)
        crc = zlib.crc32(chunk, crc)
        size += len(chunk)

    return _digest_result(sha, crc, size)

def iso_from_epoch(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value, timezone.utc).astimezone().isoformat(timespec="seconds")
