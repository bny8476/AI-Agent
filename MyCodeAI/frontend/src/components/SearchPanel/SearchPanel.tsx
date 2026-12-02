import { FormEvent, useState } from "react";
import { searchWorkspace } from "../../services/search";
import { CodeMatch, FileMatch, SearchMode, SearchResponse, SymbolMatch } from "../../types/search";

interface SearchPanelProps {
  projectId: string | null;
  onSelectFile: (path: string) => void;
}

export function SearchPanel({ projectId, onSelectFile }: SearchPanelProps) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("code");
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    if (!projectId || !query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await searchWorkspace(projectId, query.trim(), mode);
      setResponse(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="search-panel">
      <form className="search-form" onSubmit={handleSearch}>
        <input
          type="text"
          placeholder={projectId ? "Search workspace..." : "Select a project first"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          disabled={!projectId}
        />
        <div className="search-controls">
          <select value={mode} onChange={(e) => setMode(e.target.value as SearchMode)}>
            <option value="code">Code</option>
            <option value="files">Files</option>
            <option value="symbols">Symbols</option>
          </select>
          <button type="submit" disabled={!projectId || loading || !query.trim()}>
            {loading ? "..." : "Search"}
          </button>
        </div>
      </form>

      {error && <div className="error-text search-status">{error}</div>}

      <div className="search-results">
        {response && (
          <div className="search-summary">
            {response.total} result{response.total === 1 ? "" : "s"}
          </div>
        )}
        {response?.results.map((item, idx) => {
          if (response.mode === "files") {
            const f = item as FileMatch;
            return (
              <button
                key={`${f.path}-${idx}`}
                type="button"
                className="search-result-item"
                onClick={() => onSelectFile(f.path)}
              >
                <div className="result-title">{f.name}</div>
                <div className="result-sub">{f.path}</div>
              </button>
            );
          }
          if (response.mode === "symbols") {
            const s = item as SymbolMatch;
            return (
              <button
                key={`${s.file}-${s.line}-${idx}`}
                type="button"
                className="search-result-item"
                onClick={() => onSelectFile(s.file)}
              >
                <div className="result-title">
                  <span className="symbol-kind">{s.kind}</span> {s.symbol}
                </div>
                <div className="result-sub">
                  {s.file}:{s.line}
                </div>
              </button>
            );
          }
          const c = item as CodeMatch;
          return (
            <button
              key={`${c.file}-${c.line}-${idx}`}
              type="button"
              className="search-result-item"
              onClick={() => onSelectFile(c.file)}
            >
              <div className="result-sub">
                {c.file}:{c.line}
              </div>
              <div className="result-code">{c.content}</div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
