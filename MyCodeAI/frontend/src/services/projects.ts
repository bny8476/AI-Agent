import { FileContent, FileNode, Project, ProjectCreatePayload } from "../types/project";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api";

export async function listProjects(): Promise<Project[]> {
  const res = await fetch(`${API_BASE}/projects`);
  if (!res.ok) throw new Error(`Failed to list projects (${res.status})`);
  return res.json() as Promise<Project[]>;
}

export async function createProject(payload: ProjectCreatePayload): Promise<Project> {
  const res = await fetch(`${API_BASE}/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail ?? `Failed to create project (${res.status})`);
  }
  return res.json() as Promise<Project>;
}

export async function listProjectFiles(projectId: string): Promise<FileNode[]> {
  const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/files`);
  if (!res.ok) throw new Error(`Failed to list files (${res.status})`);
  return res.json() as Promise<FileNode[]>;
}

export async function readProjectFile(projectId: string, path: string): Promise<FileContent> {
  const params = new URLSearchParams({ path });
  const res = await fetch(
    `${API_BASE}/projects/${encodeURIComponent(projectId)}/file?${params.toString()}`
  );
  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail ?? `Failed to read file (${res.status})`);
  }
  return res.json() as Promise<FileContent>;
}
