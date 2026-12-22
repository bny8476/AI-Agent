import { getAuthHeaders } from "./auth";

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_BASE = RAW_BASE
  ? RAW_BASE.endsWith("/api")
    ? RAW_BASE
    : `${RAW_BASE}/api`
  : "/api";

export interface RagDocumentMetadata {
  document_id: string;
  filename: string;
  file_ext: string;
  size_bytes: number;
  version_id: string | null;
  chunks_indexed: number;
  created_at: string;
  updated_at: string;
}

export interface RagDocumentUploadResponse {
  document_id: string;
  filename: string;
  file_ext: string;
  size_bytes: number;
  version_id: string;
  chunks_indexed: number;
  stale_cleanup_failed: boolean;
}

export interface RagDocumentDeleteResponse {
  document_id: string;
  chunks_deleted: number;
}

export interface RagProjectIndexResponse {
  project_id: string;
  version_id: string;
  chunks_indexed: number;
  chunks_deleted: number;
  stale_cleanup_failed: boolean;
}

async function parseErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    if (body.detail) return body.detail;
  } catch {
    // Ignore non-JSON error responses
  }
  return fallback;
}

export async function listRagDocuments(): Promise<RagDocumentMetadata[]> {
  const res = await fetch(`${API_BASE}/rag/documents`, {
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    throw new Error(`Failed to list RAG documents (${res.status})`);
  }
  return res.json() as Promise<RagDocumentMetadata[]>;
}

export async function uploadRagDocument(file: File): Promise<RagDocumentUploadResponse> {
  const formData = new FormData();
  formData.append("file", file);

  const res = await fetch(`${API_BASE}/rag/documents`, {
    method: "POST",
    credentials: "include",
    headers: getAuthHeaders(),
    body: formData,
  });
  if (!res.ok) {
    const detail = await parseErrorDetail(res, `Failed to upload RAG document (${res.status})`);
    throw new Error(detail);
  }
  return res.json() as Promise<RagDocumentUploadResponse>;
}

export async function deleteRagDocument(documentId: string): Promise<RagDocumentDeleteResponse> {
  const res = await fetch(`${API_BASE}/rag/documents/${encodeURIComponent(documentId)}`, {
    method: "DELETE",
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const detail = await parseErrorDetail(res, `Failed to delete RAG document (${res.status})`);
    throw new Error(detail);
  }
  return res.json() as Promise<RagDocumentDeleteResponse>;
}

export async function indexRagProject(projectId: string): Promise<RagProjectIndexResponse> {
  const res = await fetch(`${API_BASE}/rag/projects/${encodeURIComponent(projectId)}/index`, {
    method: "POST",
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const detail = await parseErrorDetail(res, `Failed to index RAG project (${res.status})`);
    throw new Error(detail);
  }
  return res.json() as Promise<RagProjectIndexResponse>;
}
