"""Locate an existing one-byte rating in Nikon's IFD0 XMP packet.

Only handle the known, unambiguous layout. Never rewrite TIFF offsets or
create metadata blocks. Unsupported files can still use unmodified export.
"""
import re
import struct
from pathlib import Path


def rating_slot(source: Path) -> tuple[int, bytes]:
    error = ValueError("没有可安全更新的 NEF 星级字段，请改用原样复制")
    if source.suffix.lower() != ".nef":
        raise error
    with source.open("rb") as handle:
        header = handle.read(8)
        endian = {b"II*\0": "<", b"MM\0*": ">"}.get(header[:4])
        if not endian or len(header) != 8:
            raise error
        handle.seek(struct.unpack_from(endian + "I", header, 4)[0])
        count, = struct.unpack(endian + "H", handle.read(2))
        if count > 4096:
            raise error
        entries = struct.iter_unpack(endian + "HHII", handle.read(12 * count))
        packets = [(kind, size, offset) for tag, kind, size, offset in entries if tag == 700]
        if len(packets) != 1:
            raise error
        kind, size, offset = packets[0]
        if kind != 1 or not 0 < size <= 1024 * 1024 or offset < handle.tell() + 4:
            raise error
        handle.seek(offset)
        packet = handle.read(size)
    match = re.search(rb"<xmp:Rating>([0-5])</xmp:Rating>", packet)
    if (not match or len(packet) != size or packet.count(b"xmp:Rating") != 2
            or b"http://ns.adobe.com/xap/1.0/" not in packet):
        raise error
    return offset + match.start(1), match.group(1)
