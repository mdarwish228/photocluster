"""Helpers for building minimal ARW fixtures in tests."""

import struct
from io import BytesIO
from pathlib import Path

from PIL import Image


def jpeg_bytes(color: str = "red", size: tuple[int, int] = (64, 64)) -> bytes:
    """Create JPEG bytes for embedding in a fake ARW container."""
    buf = BytesIO()
    Image.new("RGB", size, color=color).save(buf, "JPEG")
    return buf.getvalue()


def build_minimal_arw(
    path: Path,
    jpeg: bytes,
    *,
    include_thumbnail: bytes | None = None,
) -> Path:
    """Build a minimal little-endian TIFF/ARW with embedded JPEG preview(s).

    Layout:
    - IFD0 may contain a small thumbnail JPEG
    - SubIFD contains the main preview JPEG (Sony-style)
    """
    header_size = 8

    ifd0_entry_count = 1 + (2 if include_thumbnail else 0)
    ifd0_size = 2 + ifd0_entry_count * 12 + 4
    sub_ifd_ptr_size = 4
    ifd1_entry_count = 2
    ifd1_size = 2 + ifd1_entry_count * 12 + 4

    ifd0_offset = header_size
    sub_ifd_ptr_offset = ifd0_offset + ifd0_size
    ifd1_offset = sub_ifd_ptr_offset + sub_ifd_ptr_size

    data_cursor = ifd1_offset + ifd1_size

    thumb_offset = 0
    thumb_length = 0
    if include_thumbnail is not None:
        thumb_offset = data_cursor
        thumb_length = len(include_thumbnail)
        data_cursor += thumb_length

    main_jpeg_offset = data_cursor
    main_jpeg_length = len(jpeg)

    parts: list[bytes] = [
        b"II",
        struct.pack("<H", 42),
        struct.pack("<I", ifd0_offset),
        struct.pack("<H", ifd0_entry_count),
    ]

    if include_thumbnail is not None:
        parts.append(struct.pack("<HHI", 0x0201, 4, 1))
        parts.append(struct.pack("<I", thumb_offset))
        parts.append(struct.pack("<HHI", 0x0202, 4, 1))
        parts.append(struct.pack("<I", thumb_length))

    # SubIFD (count=1): value field is the SubIFD offset directly.
    parts.append(struct.pack("<HHI", 0x014A, 4, 1))
    parts.append(struct.pack("<I", ifd1_offset))
    parts.append(struct.pack("<I", 0))
    parts.append(struct.pack("<I", ifd1_offset))  # unused padding slot

    parts.append(struct.pack("<H", ifd1_entry_count))
    parts.append(struct.pack("<HHI", 0x0201, 4, 1))
    parts.append(struct.pack("<I", main_jpeg_offset))
    parts.append(struct.pack("<HHI", 0x0202, 4, 1))
    parts.append(struct.pack("<I", main_jpeg_length))
    parts.append(struct.pack("<I", 0))

    if include_thumbnail is not None:
        parts.append(include_thumbnail)
    parts.append(jpeg)

    path.write_bytes(b"".join(parts))
    return path
