'Elysium'
from __future__ import annotations

import hashlib
import json
import re
import struct
import zlib
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024

def _png(data: bytes) -> bool:
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        return False
    pos, pixels, header = 8, bytearray(), False
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], 'big')
        end = pos + 12 + size
        if end > len(data):
            return False
        kind, body = data[pos + 4:pos + 8], data[pos + 8:end - 4]
        if zlib.crc32(kind + body) != int.from_bytes(data[end - 4:end], 'big'):
            return False
        if pos == 8:
            if kind != b'IHDR' or size != 13:
                return False
            width, height = struct.unpack('>II', body[:8])
            header = 0 < width <= 4096 and 0 < height <= 4096
        if kind == b'IDAT':
            pixels.extend(body)
        if kind == b'IEND':
            if size or end != len(data) or not header or not pixels:
                return False
            decoder = zlib.decompressobj()
            decoded = decoder.decompress(bytes(pixels), 32 * 1024 * 1024)
            return bool(decoded) and decoder.eof and not decoder.unused_data
        pos = end
    return False

def artifact_check(path: Path, expected_format: str) -> tuple[str, dict]:
    """Check the publisher's declared format and reject unknown formats."""
    proof = {'type': 'checker', 'checker': 'artifact-format-v1',
             'criterion': 'непустой ограниченный файл, соответствующий заданному формату',
             'format': expected_format, 'path': str(path)}
    try:
        if not path.is_file():
            return 'failed', {**proof, 'reason': 'обычного файла нет'}
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        if not data or len(data) > MAX_BYTES:
            return 'failed', {**proof, 'reason': 'пустой файл или превышен предел 8 MiB'}
        proof['digest'] = hashlib.sha256(data).hexdigest()
        if expected_format == 'json':
            json.loads(data)
        elif expected_format == 'png':
            if not _png(data):
                return 'failed', {**proof, 'reason': 'невалидная структура PNG'}
        else:
            return 'inconclusive', {**proof, 'reason': 'адаптера этого формата нет'}
    except (OSError, ValueError, zlib.error, struct.error) as error:
        return 'failed', {**proof, 'reason': type(error).__name__}
    return 'validated', proof

def delivery_check(scope: str, paths, receipts: list[dict]) -> tuple[str, dict]:
    """Verify delivery using receipts recorded after send_file."""
    proof = {'type': 'checker', 'checker': 'delivery-scope-v1',
             'criterion': 'каждый файл реально отправлен ровно в заданную личную область',
             'scope': scope}
    target = re.fullmatch(r'(?:tg|telegram):([1-9][0-9]{0,18})(?:#t[1-9][0-9]{0,18})?', scope)
    if not target or not receipts:
        return 'inconclusive', {**proof, 'reason': 'нет поддерживаемой квитанции доставки'}
    wanted = {str(Path(p).expanduser().resolve()) for p in paths}
    actual = {str(Path(r['path']).expanduser().resolve()) for r in receipts
              if isinstance(r, dict) and r.get('path') and r.get('scope') == scope
              and type(r.get('recipient')) is int and r['recipient'] == int(target[1])}
    ok = bool(wanted) and wanted == actual and len(receipts) == len(wanted) == len(paths)
    return ('validated' if ok else 'failed'), {**proof, 'expected': len(wanted), 'actual': len(actual)}
