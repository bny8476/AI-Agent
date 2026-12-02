import { FileContent } from "../../types/project";

interface CodeEditorProps {
  file: FileContent | null;
  loading: boolean;
  error: string | null;
}

export function CodeEditor({ file, loading, error }: CodeEditorProps) {
  if (loading) {
    return <div className="code-editor-empty">Loading file...</div>;
  }
  if (error) {
    return <div className="code-editor-empty error-text">{error}</div>;
  }
  if (!file) {
    return (
      <div className="code-editor-empty">
        Select a file from the explorer to inspect its contents.
      </div>
    );
  }

  const lines = file.content.split("\n");

  return (
    <div className="code-editor">
      <div className="code-editor-header">
        <span className="code-editor-path">{file.path}</span>
        <span className="code-editor-meta">
          {lines.length} lines · {file.size_bytes} bytes
        </span>
      </div>
      <div className="code-editor-body">
        <pre className="code-lines">
          {lines.map((line, idx) => (
            <div key={idx} className="code-line">
              <span className="line-number">{idx + 1}</span>
              <span className="line-text">{line}</span>
            </div>
          ))}
        </pre>
      </div>
    </div>
  );
}
