from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any
import uuid

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.car import Car, CarImage

# Storage configuration
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
STORAGE_BASE_DIR = Path(
    os.environ.get("CAR_IMAGE_STORAGE_DIR", str(PROJECT_ROOT / "storage" / "cars"))
)
SHOWCASE_ASSETS_DIR = PROJECT_ROOT / "assets" / "showcase_cars"

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGES_PER_CAR = 10

ALLOWED_IMAGE_CONFIG: dict[str, dict[str, Any]] = {
    "image/jpeg": {
        "extensions": {".jpg", ".jpeg"},
        "signatures": [b"\xff\xd8\xff"],
        "canonical_ext": ".jpg",
    },
    "image/png": {
        "extensions": {".png"},
        "signatures": [b"\x89PNG\r\n\x1a\n"],
        "canonical_ext": ".png",
    },
    "image/webp": {
        "extensions": {".webp"},
        "signatures": [],  # custom RIFF ... WEBP check
        "canonical_ext": ".webp",
    },
}

ALL_ALLOWED_EXTENSIONS = {
    ext
    for cfg in ALLOWED_IMAGE_CONFIG.values()
    for ext in cfg["extensions"]
}


class CarImageService:
    """
    Authoritative service for vehicle image upload, storage, and gallery management.
    
    Guarantees:
    - Files are persisted in private storage outside source code directories.
    - Safe, generated UUID filenames prevent path traversal and arbitrary writes.
    - Multi-stage content validation: file size, extension whitelist, and magic byte header inspection.
    - Tenant isolation: only the vehicle owner (or admin) can upload, set primary, or delete photos.
    - At most one image is marked primary per car at any time.
    - Zero binary image storage in PostgreSQL.
    """

    def __init__(self, db: Session, storage_dir: Path = STORAGE_BASE_DIR):
        self.db = db
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _get_car_with_ownership_check(self, car_id: uuid.UUID, owner_id: int) -> Car:
        """Verify car existence and authenticated owner authorization."""
        car = self.db.get(Car, car_id)
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Car '{car_id}' not found.",
            )
        if car.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you do not have permission to modify this vehicle's images.",
            )
        return car

    def _validate_image_file(self, file: UploadFile) -> tuple[bytes, str, str]:
        """
        Validate single upload file content, extension, and magic header bytes.
        Returns (content_bytes, matched_mime_type, canonical_extension).
        """
        original_name = file.filename or "unnamed_image"
        suffix = Path(original_name).suffix.lower()
        if suffix not in ALL_ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File extension '{suffix}' not allowed. Permitted formats: JPEG, PNG, WebP.",
            )

        content = file.file.read()
        if len(content) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Empty file upload rejected.",
            )

        if len(content) > MAX_IMAGE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File '{original_name}' size exceeds maximum allowed limit of {MAX_IMAGE_SIZE_BYTES // (1024 * 1024)} MB.",
            )

        # Magic signature validation
        matched_mime: str | None = None
        canonical_ext: str | None = None

        # Check JPEG / PNG
        for mime, cfg in ALLOWED_IMAGE_CONFIG.items():
            for sig in cfg["signatures"]:
                if content.startswith(sig):
                    matched_mime = mime
                    canonical_ext = cfg["canonical_ext"]
                    break
            if matched_mime:
                break

        # Check WebP (RIFF header + WEBP tag at offset 8)
        if not matched_mime and len(content) >= 12:
            if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
                matched_mime = "image/webp"
                canonical_ext = ".webp"

        if not matched_mime or not canonical_ext:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File '{original_name}' content does not match allowed image formats (JPEG, PNG, WebP). Magic signature validation failed.",
            )

        return content, matched_mime, canonical_ext

    def upload_images(
        self,
        car_id: uuid.UUID,
        owner_id: int,
        files: list[UploadFile],
    ) -> list[CarImage]:
        """
        Validate and upload one or more vehicle images.
        Atomic in-memory pre-validation ensures no partial orphaned files are written on error.
        """
        if not files:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No files provided for upload.",
            )

        # 1. Ownership check
        self._get_car_with_ownership_check(car_id, owner_id)

        # 2. Quota check (only active approved gallery photos count toward active limit)
        current_count = self.db.scalar(
            select(func.count(CarImage.id)).where(
                CarImage.car_id == car_id,
                CarImage.review_status == "APPROVED",
            )
        ) or 0

        if current_count + len(files) > MAX_IMAGES_PER_CAR:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Maximum {MAX_IMAGES_PER_CAR} images allowed per vehicle. Vehicle currently has {current_count} images; attempting to add {len(files)}.",
            )

        # 3. Pre-read and validate all files in memory before saving anything
        validated_payloads: list[tuple[bytes, str, str, str]] = []
        for f in files:
            content, matched_mime, canonical_ext = self._validate_image_file(f)
            validated_payloads.append((content, matched_mime, canonical_ext, f.filename or "photo"))

        # 4. Check if car already has an approved primary image
        has_primary = self.db.scalar(
            select(CarImage.id).where(
                CarImage.car_id == car_id,
                CarImage.review_status == "APPROVED",
                CarImage.is_primary.is_(True),
            ).limit(1)
        ) is not None

        # 5. Persist files to disk and create database records
        car_dir = self.storage_dir / str(car_id)
        car_dir.mkdir(parents=True, exist_ok=True)

        created_images: list[CarImage] = []
        saved_file_paths: list[Path] = []

        try:
            for idx, (content, matched_mime, canonical_ext, orig_name) in enumerate(validated_payloads):
                image_id = uuid.uuid4()
                filename = f"{image_id.hex}{canonical_ext}"
                disk_path = car_dir / filename

                with open(disk_path, "wb") as disk_file:
                    disk_file.write(content)
                saved_file_paths.append(disk_path)

                is_primary = False
                if not has_primary and idx == 0:
                    is_primary = True
                    has_primary = True

                rel_path = f"cars/{car_id}/{filename}"
                car_img = CarImage(
                    id=image_id,
                    car_id=car_id,
                    file_path=rel_path,
                    file_name=orig_name,
                    content_type=matched_mime,
                    file_size_bytes=len(content),
                    is_primary=is_primary,
                    display_order=current_count + idx,
                )
                self.db.add(car_img)
                created_images.append(car_img)

            self.db.flush()
            return created_images

        except Exception as e:
            # Clean up any disk files written during failed batch
            for p in saved_file_paths:
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to persist vehicle photos: {e}",
            )

    def list_car_images(self, car_id: uuid.UUID, is_public: bool = True) -> list[CarImage]:
        """
        List vehicle images in gallery order (primary first, then display_order, then created_at).
        """
        car = self.db.get(Car, car_id)
        if not car:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Car '{car_id}' not found.",
            )
        if is_public and not car.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Car '{car_id}' is not active.",
            )

        stmt = (
            select(CarImage)
            .where(
                CarImage.car_id == car_id,
                CarImage.review_status == "APPROVED",
            )
            .order_by(CarImage.is_primary.desc(), CarImage.display_order.asc(), CarImage.created_at.asc())
        )
        return list(self.db.scalars(stmt).all())

    def set_primary_image(
        self,
        car_id: uuid.UUID,
        image_id: uuid.UUID,
        owner_id: int,
    ) -> CarImage:
        """
        Set a specific image as the primary cover photo for the vehicle.
        Atomically unsets any existing primary photo for this vehicle.
        """
        self._get_car_with_ownership_check(car_id, owner_id)

        target_img = self.db.execute(
            select(CarImage).where(
                CarImage.id == image_id,
                CarImage.car_id == car_id,
                CarImage.review_status == "APPROVED",
            )
        ).scalar_one_or_none()

        if not target_img:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Image '{image_id}' not found for car '{car_id}'.",
            )

        # Unset all primary images for this car
        self.db.execute(
            update(CarImage)
            .where(CarImage.car_id == car_id, CarImage.is_primary.is_(True))
            .values(is_primary=False)
        )

        target_img.is_primary = True
        self.db.flush()
        return target_img

    def delete_image(
        self,
        car_id: uuid.UUID,
        image_id: uuid.UUID,
        owner_id: int,
    ) -> dict[str, Any]:
        """
        Remove a vehicle image and its stored file.
        If the deleted photo was primary and other photos remain, automatically promotes the next photo to primary.
        """
        self._get_car_with_ownership_check(car_id, owner_id)

        target_img = self.db.execute(
            select(CarImage).where(
                CarImage.id == image_id,
                CarImage.car_id == car_id,
                CarImage.review_status == "APPROVED",
            )
        ).scalar_one_or_none()

        if not target_img:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Image '{image_id}' not found for car '{car_id}'.",
            )

        was_primary = target_img.is_primary
        disk_filename = Path(target_img.file_path).name
        disk_path = self.storage_dir / str(car_id) / disk_filename

        self.db.delete(target_img)
        self.db.flush()

        # If deleted image was primary, promote next available approved image
        if was_primary:
            next_img = self.db.execute(
                select(CarImage)
                .where(
                    CarImage.car_id == car_id,
                    CarImage.review_status == "APPROVED",
                )
                .order_by(CarImage.display_order.asc(), CarImage.created_at.asc())
                .limit(1)
            ).scalar_one_or_none()

            if next_img:
                next_img.is_primary = True
                self.db.flush()

        # Remove physical file from storage
        try:
            if disk_path.exists():
                disk_path.unlink()
        except OSError:
            pass

        return {
            "car_id": car_id,
            "image_id": image_id,
            "status": "DELETED",
            "message": "Vehicle image successfully removed.",
        }

    def get_image_file(
        self,
        car_id: uuid.UUID,
        image_id: uuid.UUID,
    ) -> tuple[Path, str, str]:
        """
        Retrieve image file path and content type for HTTP serving.
        """
        car_img = self.db.execute(
            select(CarImage).where(
                CarImage.id == image_id,
                CarImage.car_id == car_id,
                CarImage.review_status == "APPROVED",
            )
        ).scalar_one_or_none()

        if not car_img or car_img.car_id != car_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Image '{image_id}' not found for vehicle '{car_id}'.",
            )

        expected_prefix = f"cars/{car_id}/"
        if car_img.file_path and "/" in car_img.file_path and not car_img.file_path.startswith(expected_prefix):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Image '{image_id}' does not belong to vehicle '{car_id}'.",
            )

        disk_filename = Path(car_img.file_path).name
        disk_path = self.storage_dir / str(car_id) / disk_filename
        if not disk_path.exists():
            showcase_path = SHOWCASE_ASSETS_DIR / str(car_id) / disk_filename
            if showcase_path.exists():
                disk_path = showcase_path

        if not disk_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Physical file for image '{image_id}' not found on storage.",
            )

        return disk_path, car_img.content_type, car_img.file_name

