"""Tests for ARWHasher and TiffEmbeddedJpegExtractor."""

import struct
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from photocluster.internal.hasher.arw import (
    ARW_EXTENSIONS,
    ARWHasher,
    TiffEmbeddedJpegExtractor,
)
from photocluster.internal.models.image import ImageHash
from tests.arw_support import build_minimal_arw, jpeg_bytes


class TestTiffEmbeddedJpegExtractor:
    """Tests for TiffEmbeddedJpegExtractor."""

    def test_extracts_embedded_jpeg(self, temp_dir):
        """Test extractor returns embedded JPEG bytes."""
        jpeg = jpeg_bytes("blue")
        arw_path = build_minimal_arw(temp_dir / "photo.arw", jpeg)

        result = TiffEmbeddedJpegExtractor().extract(arw_path)

        assert result[:2] == b"\xff\xd8"
        assert result == jpeg

    def test_prefers_largest_jpeg(self, temp_dir):
        """Test extractor prefers the largest embedded JPEG over a thumbnail."""
        thumb = jpeg_bytes("black", size=(16, 16))
        preview = jpeg_bytes("white", size=(128, 128))
        arw_path = build_minimal_arw(
            temp_dir / "photo.arw",
            preview,
            include_thumbnail=thumb,
        )

        result = TiffEmbeddedJpegExtractor().extract(arw_path)

        assert len(result) == len(preview)
        assert result == preview

    def test_extract_missing_jpeg_raises(self, temp_dir):
        """Test extractor raises when no JPEG preview is present."""
        path = temp_dir / "empty.arw"
        path.write_bytes(b"II" + struct.pack("<HI", 42, 8) + struct.pack("<HI", 0, 0))

        with pytest.raises(OSError, match="No embedded JPEG"):
            TiffEmbeddedJpegExtractor().extract(path)


class TestARWHasher:
    """Tests for ARWHasher class."""

    def test_can_hash_arw_file(self, temp_dir):
        """Test can_hash returns True for .arw files."""
        path = temp_dir / "photo.arw"
        path.touch()
        assert ARWHasher.can_hash(path) is True

    def test_can_hash_returns_false_for_non_arw(self, temp_dir):
        """Test can_hash returns False for non-ARW files."""
        path = temp_dir / "photo.jpg"
        path.touch()
        assert ARWHasher.can_hash(path) is False

    def test_can_hash_case_insensitive(self, temp_dir):
        """Test can_hash is case insensitive."""
        path = temp_dir / "photo.ARW"
        path.touch()
        assert ARWHasher.can_hash(path) is True

    def test_hash_returns_image_hash(self, temp_dir):
        """Test hash method returns ImageHash object."""
        arw_path = build_minimal_arw(temp_dir / "photo.arw", jpeg_bytes())
        result = ARWHasher.hash(arw_path)

        assert isinstance(result, ImageHash)
        assert result.path == arw_path

    def test_hash_returns_numpy_array(self, temp_dir):
        """Test hash returns numpy array of expected shape."""
        arw_path = build_minimal_arw(temp_dir / "photo.arw", jpeg_bytes())
        result = ARWHasher.hash(arw_path)

        assert isinstance(result.hash, np.ndarray)
        assert result.hash.dtype == np.uint8
        assert len(result.hash) == 64

    def test_hash_same_preview_produces_same_hash(self, temp_dir):
        """Test that the same embedded preview produces the same hash."""
        jpeg = jpeg_bytes("green")
        arw1 = build_minimal_arw(temp_dir / "a.arw", jpeg)
        arw2 = build_minimal_arw(temp_dir / "b.arw", jpeg)

        hash1 = ARWHasher.hash(arw1)
        hash2 = ARWHasher.hash(arw2)

        assert np.array_equal(hash1.hash, hash2.hash)

    def test_hash_different_previews_produce_different_hashes(self, temp_dir):
        """Test that different previews produce different hashes."""
        arw1 = build_minimal_arw(temp_dir / "a.arw", jpeg_bytes("red"))

        buf = BytesIO()
        img = Image.new("RGB", (100, 100))
        pixels = []
        for y in range(100):
            for x in range(100):
                if (x // 10 + y // 10) % 2 == 0:
                    pixels.append((255, 255, 255))
                else:
                    pixels.append((0, 0, 0))
        img.putdata(pixels)
        img.save(buf, "JPEG")
        arw2 = build_minimal_arw(temp_dir / "b.arw", buf.getvalue())

        hash1 = ARWHasher.hash(arw1)
        hash2 = ARWHasher.hash(arw2)

        assert not np.array_equal(hash1.hash, hash2.hash)

    def test_hash_nonexistent_file_raises_error(self, temp_dir):
        """Test that hashing nonexistent file raises error."""
        nonexistent = temp_dir / "missing.arw"

        with pytest.raises((OSError, FileNotFoundError)):
            ARWHasher.hash(nonexistent)

    def test_arw_extensions_constant(self):
        """Test ARW_EXTENSIONS constant is defined."""
        assert isinstance(ARW_EXTENSIONS, list)
        assert ".arw" in ARW_EXTENSIONS
