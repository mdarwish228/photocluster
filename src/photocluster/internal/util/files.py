"""File utilities for PhotoCluster."""

import logging
import shutil
from pathlib import Path

from ..models.image import ClusteredImage

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".arw"}


def find_image_files(directory: Path) -> list[Path]:
    """Find all supported image files (JPEG, ARW) in a directory recursively.

    Matching is case-insensitive (e.g. ``.JPG`` / ``.ARW`` are included).

    Args:
        directory: Directory to search for images

    Returns:
        List of Path objects pointing to image files
    """
    logger.debug(f"Searching for image files in {directory}")
    files = [
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    ]
    logger.debug(f"Found {len(files)} image files")
    return files


def group_image_files(clustered_images: list[ClusteredImage], out_dir: Path) -> None:
    """Organize images into cluster-based subdirectories.

    Files are moved (not copied) to their respective cluster folders.

    Args:
        clustered_images: List of ClusteredImage objects with path and cluster_id
        out_dir: Output directory root
    """
    logger.info(f"Organizing {len(clustered_images)} images into groups")
    out_path = out_dir
    out_path.mkdir(parents=True, exist_ok=True)

    UNIQUE_CLUSTER_ID = -1
    moved_count = 0

    for clustered in clustered_images:
        if clustered.cluster_id == UNIQUE_CLUSTER_ID:
            logger.debug(f"Skipping noise point: {clustered.path.name}")
            continue
        cluster_name = f"group_{clustered.cluster_id}"
        cluster_dir = out_path / cluster_name
        cluster_dir.mkdir(parents=True, exist_ok=True)

        destination = cluster_dir / clustered.path.name
        shutil.move(str(clustered.path), str(destination))
        moved_count += 1

    logger.info(f"Moved {moved_count} images to cluster directories")
