export interface Project {
  project_id: string;
  name: string;
  workspace_path: string;
  repository?: string | null;
  branch: string;
  index_status: "not_indexed" | "indexing" | "complete" | "error";
  created_at: string;
  updated_at: string;
}

export interface ProjectCreatePayload {
  name: string;
  workspace_path: string;
  repository?: string;
  branch?: string;
}

export interface FileNode {
  name: string;
  path: string;
  type: "file" | "directory";
  children?: FileNode[] | null;
}

export interface FileContent {
  path: string;
  name: string;
  content: string;
  size_bytes: number;
}
