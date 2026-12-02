import { FormEvent, useState } from "react";
import { Project, ProjectCreatePayload } from "../../types/project";

interface ProjectSelectorProps {
  projects: Project[];
  selectedProjectId: string | null;
  onSelect: (projectId: string) => void;
  onCreate: (payload: ProjectCreatePayload) => Promise<void>;
}

export function ProjectSelector({
  projects,
  selectedProjectId,
  onSelect,
  onCreate,
}: ProjectSelectorProps) {
  const [showForm, setShowForm] = useState(false);
  const [name, setName] = useState("");
  const [workspacePath, setWorkspacePath] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim() || !workspacePath.trim()) return;
    setError(null);
    setSubmitting(true);
    try {
      await onCreate({ name: name.trim(), workspace_path: workspacePath.trim() });
      setName("");
      setWorkspacePath("");
      setShowForm(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add project");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="project-selector">
      <div className="project-selector-row">
        <select
          value={selectedProjectId ?? ""}
          onChange={(e) => e.target.value && onSelect(e.target.value)}
          aria-label="Select project"
        >
          <option value="" disabled>
            Select a project...
          </option>
          {projects.map((p) => (
            <option key={p.project_id} value={p.project_id}>
              {p.name}
            </option>
          ))}
        </select>
        <button type="button" className="btn-secondary" onClick={() => setShowForm((s) => !s)}>
          {showForm ? "Cancel" : "+ Add"}
        </button>
      </div>

      {showForm && (
        <form className="project-create-form" onSubmit={handleSubmit}>
          <input
            type="text"
            placeholder="Project name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
          <input
            type="text"
            placeholder="Workspace path (e.g. C:\path\to\repo)"
            value={workspacePath}
            onChange={(e) => setWorkspacePath(e.target.value)}
            required
          />
          {error && <div className="error-text">{error}</div>}
          <button type="submit" disabled={submitting}>
            {submitting ? "Adding..." : "Add Project"}
          </button>
        </form>
      )}
    </div>
  );
}
