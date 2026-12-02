import { useEffect, useState } from "react";
import { ChatPanel } from "./components/Chat/ChatPanel";
import { CodeEditor } from "./components/CodeEditor/CodeEditor";
import { FileExplorer } from "./components/FileExplorer/FileExplorer";
import { ModeSwitcher } from "./components/ModeSwitcher/ModeSwitcher";
import { ProjectSelector } from "./components/ProjectSelector/ProjectSelector";
import { SearchPanel } from "./components/SearchPanel/SearchPanel";
import { fetchHealth } from "./services/api";
import {
  createProject,
  listProjectFiles,
  listProjects,
  readProjectFile,
} from "./services/projects";
import { AppMode, HealthResponse } from "./types/chat";
import { FileContent, FileNode, Project, ProjectCreatePayload } from "./types/project";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [files, setFiles] = useState<FileNode[]>([]);
  const [selectedFilePath, setSelectedFilePath] = useState<string | null>(null);
  const [fileContent, setFileContent] = useState<FileContent | null>(null);
  const [fileLoading, setFileLoading] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [sidebarTab, setSidebarTab] = useState<"files" | "search">("files");
  const [appMode, setAppMode] = useState<AppMode>("codex");

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch((err: unknown) => {
        setHealthError(err instanceof Error ? err.message : "Backend offline");
      });

    listProjects()
      .then((items) => {
        setProjects(items);
        if (items.length > 0) {
          setSelectedProjectId(items[0].project_id);
        }
      })
      .catch(() => {
        // Ignore initial project list error if backend is offline
      });
  }, []);

  useEffect(() => {
    if (!selectedProjectId) {
      setFiles([]);
      setSelectedFilePath(null);
      setFileContent(null);
      return;
    }

    listProjectFiles(selectedProjectId)
      .then(setFiles)
      .catch(() => setFiles([]));
  }, [selectedProjectId]);

  async function handleCreateProject(payload: ProjectCreatePayload) {
    const created = await createProject(payload);
    setProjects((prev) => [...prev, created]);
    setSelectedProjectId(created.project_id);
  }

  async function handleSelectFile(path: string) {
    if (!selectedProjectId) return;
    setSelectedFilePath(path);
    setFileLoading(true);
    setFileError(null);
    try {
      const content = await readProjectFile(selectedProjectId, path);
      setFileContent(content);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : "Failed to read file");
      setFileContent(null);
    } finally {
      setFileLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="top-bar">
        <div className="brand">MyAI</div>
        <ModeSwitcher mode={appMode} onChange={setAppMode} />
        <div className="status-pill">
          {health ? (
            <span>
              Connected: {health.provider} ({health.model})
            </span>
          ) : (
            <span className="status-offline">{healthError ?? "Connecting..."}</span>
          )}
        </div>
      </header>

      {appMode === "chat" ? (
        <main className="chat-only-layout">
          <ChatPanel mode="chat" />
        </main>
      ) : (
        <main className="ide-layout">
          <aside className="sidebar-pane">
            <ProjectSelector
              projects={projects}
              selectedProjectId={selectedProjectId}
              onSelect={setSelectedProjectId}
              onCreate={handleCreateProject}
            />
            <div className="sidebar-tabs">
              <button
                type="button"
                className={sidebarTab === "files" ? "tab-active" : ""}
                onClick={() => setSidebarTab("files")}
              >
                Files
              </button>
              <button
                type="button"
                className={sidebarTab === "search" ? "tab-active" : ""}
                onClick={() => setSidebarTab("search")}
              >
                Search
              </button>
            </div>
            {sidebarTab === "files" ? (
              <FileExplorer
                files={files}
                selectedPath={selectedFilePath}
                onSelectFile={handleSelectFile}
              />
            ) : (
              <SearchPanel projectId={selectedProjectId} onSelectFile={handleSelectFile} />
            )}
          </aside>

          <section className="editor-pane">
            <CodeEditor file={fileContent} loading={fileLoading} error={fileError} />
          </section>

          <aside className="chat-pane">
            <ChatPanel mode="codex" projectId={selectedProjectId} />
          </aside>
        </main>
      )}
    </div>
  );
}

export default App;
