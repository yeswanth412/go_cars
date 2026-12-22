import apiClient from './client';
import type { DocumentUploadResponse, StorageConfigStatus } from '../types/verification';

export async function uploadDocument(
  file: File,
  docType: string = 'GENERAL'
): Promise<DocumentUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('doc_type', docType);

  const response = await apiClient.post<DocumentUploadResponse>(
    '/api/v1/documents/upload',
    formData,
    {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    }
  );
  return response.data;
}

export async function getDocumentMetadata(docId: string): Promise<DocumentUploadResponse> {
  const response = await apiClient.get<DocumentUploadResponse>(`/api/v1/documents/${docId}`);
  return response.data;
}

export async function getStorageStatus(): Promise<StorageConfigStatus> {
  const response = await apiClient.get<StorageConfigStatus>('/api/v1/documents/storage-status');
  return response.data;
}

export function getDocumentDownloadUrl(docId: string): string {
  return `/api/v1/documents/${docId}/download`;
}
