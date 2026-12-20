import hashlib
import zlib
from datetime import datetime, timezone

CHUNK_SIZE = 1024 * 1024

def digest_stream(stream):
    sha = hashlib.sha256()
    crc = 0
    size = 0
    while True:
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        sha.update(chunk)
        crc = zlib.crc32(chunk, crc)
        size += len(chunk)
    return size, sha.hexdigest(), f"{crc & 0xffffffff:08x}"

def iso_from_epoch(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value, timezone.utc).astimezone().isoformat(timespec="seconds")
