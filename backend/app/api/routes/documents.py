import io
from typing import Any
import uuid
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import StreamingResponse

from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.verification import (
    DocumentUploadResponse,
    StorageConfigStatusResponse,
)
from app.services.document_storage_service import DocumentStorageService

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload verification document with magic-byte and size validation",
)
def upload_document(
    file: UploadFile = File(...),
    doc_type: str = Form(default="GENERAL"),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    Secure document submission:
    - Max size 5 MB.
    - Magic header verification for PDF, PNG, JPEG.
    - Tenant-isolated storage outside docroot.
    - Never marked verified purely by upload.
    """
    service = DocumentStorageService()
    return service.upload_document(
        uploader=current_user,
        file=file,
        doc_type=doc_type,
    )


@router.get(
    "/storage-status",
    response_model=StorageConfigStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get document storage configuration and security parameters",
)
def get_storage_status() -> Any:
    service = DocumentStorageService()
    return service.get_storage_status()


@router.get(
    "/{doc_id}",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_200_OK,
    summary="Get document metadata with tenant isolation",
)
def get_document_metadata(
    doc_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
) -> Any:
    service = DocumentStorageService()
    record = service.get_document_record(doc_id=doc_id, requesting_user=current_user)
    return DocumentUploadResponse(
        id=uuid.UUID(record["id"]),
        user_id=record["user_id"],
        doc_type=record["doc_type"],
        original_filename=record["original_filename"],
        content_type=record["content_type"],
        file_size_bytes=record["file_size_bytes"],
        status=record.get("status", "UPLOADED"),
        created_at=record["created_at"],
    )


@router.get(
    "/{doc_id}/download",
    status_code=status.HTTP_200_OK,
    summary="Download or preview document binary with authorized access",
)
def download_document(
    doc_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    service = DocumentStorageService()
    data, content_type, filename = service.get_document_binary(
        doc_id=doc_id,
        requesting_user=current_user,
    )
    return StreamingResponse(
        io.BytesIO(data),
        media_type=content_type,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
