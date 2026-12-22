from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any
import uuid

from fastapi import HTTPException, UploadFile, status

from app.models.user import User
from app.schemas.verification import DocumentUploadResponse, StorageConfigStatusResponse

# Storage configuration
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
STORAGE_BASE_DIR = Path(os.environ.get("DOCUMENT_STORAGE_DIR", str(PROJECT_ROOT / "storage" / "documents")))
RECORDS_FILE = Path(os.environ.get("DOCUMENT_RECORDS_FILE", str(PROJECT_ROOT / "storage" / "records" / "documents.json")))

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_MIME_TYPES = {
    "application/pdf": [b"%PDF"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/jpeg": [b"\xff\xd8\xff"],
}
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}


class DocumentStorageService:
    """
    Secure document storage and retrieval service.
    
    Guarantees:
    - Files are stored in a private directory outside any web server document root.
    - Files are named using random UUIDs and never expose client-supplied filenames or paths.
    - Rigorous content inspection: enforces size limits, extension whitelist, and magic byte validation.
    - Strict tenant isolation: only the document owner or an ADMIN can download/view document contents.
    - Never automatically marks a document as verified merely because an upload succeeded.
    """

    _lock = threading.Lock()

    def __init__(self, storage_dir: Path = STORAGE_BASE_DIR, records_file: Path = RECORDS_FILE):
        self.storage_dir = storage_dir
        self.records_file = records_file
        self._ensure_storage_directories()

    def _ensure_storage_directories(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.records_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.records_file.exists():
            with self._lock:
                if not self.records_file.exists():
                    self.records_file.write_text("{}", encoding="utf-8")

    def _load_records(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            lockfile_path = self.records_file.with_suffix(".lock")
            try:
                with open(lockfile_path, "a") as lock_f:
                    try:
                        import fcntl
                        fcntl.flock(lock_f, fcntl.LOCK_SH)
                    except (ImportError, OSError):
                        pass
                    try:
                        content = self.records_file.read_text(encoding="utf-8")
                        return json.loads(content) if content.strip() else {}
                    finally:
                        try:
                            import fcntl
                            fcntl.flock(lock_f, fcntl.LOCK_UN)
                        except (ImportError, OSError):
                            pass
            except Exception:
                try:
                    content = self.records_file.read_text(encoding="utf-8")
                    return json.loads(content) if content.strip() else {}
                except Exception:
                    return {}

    def _save_records(self, records: dict[str, dict[str, Any]]) -> None:
        with self._lock:
            lockfile_path = self.records_file.with_suffix(".lock")
            with open(lockfile_path, "w") as lock_f:
                try:
                    import fcntl
                    fcntl.flock(lock_f, fcntl.LOCK_EX)
                except (ImportError, OSError):
                    pass
                try:
                    temp_file = self.records_file.with_suffix(".tmp")
                    temp_file.write_text(json.dumps(records, indent=2, default=str), encoding="utf-8")
                    temp_file.replace(self.records_file)
                finally:
                    try:
                        import fcntl
                        fcntl.flock(lock_f, fcntl.LOCK_UN)
                    except (ImportError, OSError):
                        pass

    def get_storage_status(self) -> StorageConfigStatusResponse:
        """Inspect storage operational status."""
        return StorageConfigStatusResponse(
            is_enabled=True,
            provider="local_secure",
            max_file_size_mb=MAX_FILE_SIZE_BYTES // (1024 * 1024),
            allowed_types=list(ALLOWED_MIME_TYPES.keys()),
        )

    def upload_document(
        self,
        uploader: User,
        file: UploadFile,
        doc_type: str,
    ) -> DocumentUploadResponse:
        """
        Validate, securely persist, and register a private document upload.
        """
        # 1. Filename and extension check
        original_filename = file.filename or "unnamed_document"
        suffix = Path(original_filename).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File extension '{suffix}' not allowed. Permitted extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            )

        # 2. Read content & check size limit
        content = file.file.read()
        if len(content) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Empty file upload rejected.",
            )
        if len(content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File size exceeds maximum allowed limit of {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB.",
            )

        # 3. Magic header byte validation (do not trust client MIME type alone)
        content_type = file.content_type or "application/octet-stream"
        matched_mime: str | None = None
        for mime, magic_signatures in ALLOWED_MIME_TYPES.items():
            for sig in magic_signatures:
                if content.startswith(sig):
                    matched_mime = mime
                    break
            if matched_mime:
                break

        if not matched_mime:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match allowed document types (PDF, PNG, JPEG). Magic signature validation failed.",
            )

        # 4. Generate secure UUID filename and store file in private storage
        doc_id = uuid.uuid4()
        storage_filename = f"{doc_id.hex}.bin"
        file_path = self.storage_dir / storage_filename

        try:
            with open(file_path, "wb") as f:
                f.write(content)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to persist document to secure storage: {e}",
            )

        # 5. Persist document metadata record
        now = datetime.now(timezone.utc)
        record = {
            "id": str(doc_id),
            "user_id": uploader.id,
            "doc_type": doc_type.strip().upper(),
            "original_filename": original_filename,
            "storage_filename": storage_filename,
            "content_type": matched_mime,
            "file_size_bytes": len(content),
            "status": "UPLOADED",
            "created_at": now.isoformat(),
        }

        records = self._load_records()
        records[str(doc_id)] = record
        self._save_records(records)

        return DocumentUploadResponse(
            id=doc_id,
            user_id=uploader.id,
            doc_type=doc_type.strip().upper(),
            original_filename=original_filename,
            content_type=matched_mime,
            file_size_bytes=len(content),
            status="UPLOADED",
            created_at=now,
        )

    def get_document_record(self, doc_id: uuid.UUID, requesting_user: User) -> dict[str, Any]:
        """
        Fetch document metadata with tenant isolation checks.
        """
        records = self._load_records()
        record = records.get(str(doc_id))
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document '{doc_id}' not found.",
            )

        # Security check: Only document owner or an ADMIN may access
        is_owner = record["user_id"] == requesting_user.id
        is_admin = getattr(requesting_user, "current_role", requesting_user.role) == "ADMIN"

        if not is_owner and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: you do not have permission to view this document.",
            )

        return record

    def get_document_binary(self, doc_id: uuid.UUID, requesting_user: User) -> tuple[bytes, str, str]:
        """
        Retrieve raw document binary with tenant isolation checks.
        Returns: (binary_bytes, content_type, filename)
        """
        record = self.get_document_record(doc_id, requesting_user)
        file_path = (self.storage_dir / record["storage_filename"]).resolve()

        # Strict path traversal guard
        if not str(file_path).startswith(str(self.storage_dir.resolve())):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: invalid document storage path traversal attempt.",
            )

        if not file_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document file content not found in secure storage.",
            )

        try:
            data = file_path.read_bytes()
            return data, record["content_type"], record["original_filename"]
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to read document binary: {e}",
            )

    def delete_document(self, doc_id: uuid.UUID, requesting_user: User) -> dict[str, Any]:
        """
        Remove document from secure storage.
        """
        record = self.get_document_record(doc_id, requesting_user)
        file_path = (self.storage_dir / record["storage_filename"]).resolve()

        # Strict path traversal guard
        if not str(file_path).startswith(str(self.storage_dir.resolve())):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: invalid document storage path traversal attempt.",
            )

        if file_path.exists():
            try:
                file_path.unlink()
            except Exception:
                pass

        records = self._load_records()
        if str(doc_id) in records:
            del records[str(doc_id)]
            self._save_records(records)

        return {"message": "Document deleted successfully.", "id": str(doc_id)}
