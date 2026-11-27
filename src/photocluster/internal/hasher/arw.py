"""ARW hasher implementation for PhotoCluster.

Sony ARW files are TIFF-based containers that embed one or more JPEG previews.
This module extracts the largest embedded JPEG and computes a perceptual hash
from it, without decoding full RAW sensor data.
"""

from __future__ import annotations

import logging
import struct
from io import BytesIO
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image

from ..models.image import ImageHash
from .base import AbstractHasher

logger = logging.getLogger(__name__)

ARW_EXTENSIONS = [".arw"]

# Cap preview decode size before hashing (phash already downsamples further).
MAX_PREVIEW_EDGE = 1024

# TIFF / EXIF tags used by Sony ARW (and other TIFF-based RAWs).
_TAG_JPEG_OFFSET = 0x0201  # JPEGInterchangeFormat
_TAG_JPEG_LENGTH = 0x0202  # JPEGInterchangeFormatLength
_TAG_SUB_IFD = 0x014A

_TIFF_TYPE_SIZES = {
    1: 1,  # BYTE
    2: 1,  # ASCII
    3: 2,  # SHORT
    4: 4,  # LONG
    5: 8,  # RATIONAL
    7: 1,  # UNDEFINED
    9: 4,  # SLONG
    10: 8,  # SRATIONAL
}


class TiffEmbeddedJpegExtractor:
    """Extract embedded JPEG previews from TIFF-based RAW containers (e.g. ARW)."""

    def extract(self, path: Path) -> bytes:
        """Return the largest embedded JPEG found in the file.

        Args:
            path: Path to a TIFF-based RAW file

        Returns:
            Raw JPEG bytes of the largest embedded preview

        Raises:
            OSError: If the file cannot be read or contains no usable JPEG preview
        """
        data = path.read_bytes()
        jpeg = self.extract_from_bytes(data)
        if jpeg is None:
            raise OSError(f"No embedded JPEG preview found in {path}")
        return jpeg

    def extract_from_bytes(self, data: bytes) -> bytes | None:
        """Scan TIFF IFDs (and SubIFDs) for embedded JPEGs; return the largest."""
        if len(data) < 8:
            return None

        endian = data[:2]
        if endian == b"II":
            endian_char = "<"
        elif endian == b"MM":
            endian_char = ">"
        else:
            return None

        magic = struct.unpack(f"{endian_char}H", data[2:4])[0]
        if magic != 42:
            return None

        ifd_offset = struct.unpack(f"{endian_char}I", data[4:8])[0]
        candidates: list[bytes] = []
        visited: set[int] = set()

        self._walk_ifd_chain(data, ifd_offset, endian_char, candidates, visited)

        if not candidates:
            return None
        return max(candidates, key=len)

    def _walk_ifd_chain(
        self,
        data: bytes,
        ifd_offset: int,
        endian_char: str,
        candidates: list[bytes],
        visited: set[int],
    ) -> None:
        """Follow an IFD linked list, collecting JPEG candidates and SubIFDs."""
        while ifd_offset and ifd_offset not in visited:
            visited.add(ifd_offset)
            next_offset = self._scan_ifd(
                data, ifd_offset, endian_char, candidates, visited
            )
            ifd_offset = next_offset

    def _scan_ifd(
        self,
        data: bytes,
        offset: int,
        endian_char: str,
        candidates: list[bytes],
        visited: set[int],
    ) -> int:
        """Scan one IFD; append any JPEG found; recurse into SubIFDs; return next IFD."""
        if offset + 2 > len(data):
            return 0

        entry_count = struct.unpack(f"{endian_char}H", data[offset : offset + 2])[0]
        entries_start = offset + 2
        entries_end = entries_start + entry_count * 12
        if entries_end + 4 > len(data):
            return 0

        jpeg_offset: int | None = None
        jpeg_length: int | None = None
        sub_ifd_offsets: list[int] = []

        for i in range(entry_count):
            entry = entries_start + i * 12
            tag, typ, count = struct.unpack(
                f"{endian_char}HHI", data[entry : entry + 8]
            )
            value_or_offset = struct.unpack(
                f"{endian_char}I", data[entry + 8 : entry + 12]
            )[0]

            if tag == _TAG_JPEG_OFFSET:
                jpeg_offset = value_or_offset
            elif tag == _TAG_JPEG_LENGTH:
                jpeg_length = value_or_offset
            elif tag == _TAG_SUB_IFD:
                sub_ifd_offsets.extend(
                    self._read_long_values(
                        data, typ, count, value_or_offset, endian_char
                    )
                )

        if jpeg_offset is not None and jpeg_length is not None and jpeg_length > 0:
            start = jpeg_offset
            end = start + jpeg_length
            if end <= len(data) and data[start : start + 2] == b"\xff\xd8":
                candidates.append(data[start:end])

        for sub_offset in sub_ifd_offsets:
            self._walk_ifd_chain(data, sub_offset, endian_char, candidates, visited)

        return struct.unpack(f"{endian_char}I", data[entries_end : entries_end + 4])[0]

    def _read_long_values(
        self,
        data: bytes,
        typ: int,
        count: int,
        value_or_offset: int,
        endian_char: str,
    ) -> list[int]:
        """Read one or more LONG values from an IFD entry."""
        if typ != 4:  # LONG
            return []

        type_size = _TIFF_TYPE_SIZES.get(typ, 0)
        total = type_size * count
        if total <= 4:
            return [value_or_offset] if count == 1 else []

        start = value_or_offset
        end = start + total
        if end > len(data):
            return []

        return list(struct.unpack(f"{endian_char}{count}I", data[start:end]))


class ARWHasher(AbstractHasher):
    """ARW image hasher using embedded JPEG preview + perceptual hash (phash)."""

    _extractor = TiffEmbeddedJpegExtractor()

    @staticmethod
    def can_hash(path: Path) -> bool:
        """Check if the file is a Sony ARW image.

        Args:
            path: Path to the image file

        Returns:
            True if the file has an ARW extension, False otherwise
        """
        return path.suffix.lower() in ARW_EXTENSIONS

    @staticmethod
    def hash(path: Path) -> ImageHash:
        """Extract the ARW embedded JPEG preview and compute its perceptual hash.

        The largest embedded JPEG is used. The preview is optionally downscaled
        before hashing to limit memory when camera previews are near full-res.

        Args:
            path: Path to the ARW file

        Returns:
            ImageHash object containing the hash and path

        Raises:
            OSError: If the ARW cannot be read or no JPEG preview is present
        """
        try:
            jpeg_bytes = ARWHasher._extractor.extract(path)
            with Image.open(BytesIO(jpeg_bytes)) as img:
                img = img.convert("RGB")
                img.thumbnail((MAX_PREVIEW_EDGE, MAX_PREVIEW_EDGE))
                hash_bits = imagehash.phash(img).hash.flatten().astype(np.uint8)
            logger.debug(f"Computed ARW hash for {path.name}")
            return ImageHash(path=path, hash=hash_bits)
        except Exception as e:
            logger.error(f"Failed to hash ARW {path}: {e}")
            raise
