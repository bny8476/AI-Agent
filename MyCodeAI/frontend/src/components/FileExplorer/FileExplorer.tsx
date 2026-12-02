import { useState } from "react";
import { FileNode } from "../../types/project";

interface FileExplorerProps {
  files: FileNode[];
  selectedPath: string | null;
  onSelectFile: (path: string) => void;
}

function TreeNode({
  node,
  selectedPath,
  onSelectFile,
  depth,
}: {
  node: FileNode;
  selectedPath: string | null;
  onSelectFile: (path: string) => void;
  depth: number;
}) {
  const [expanded, setExpanded] = useState(depth < 1);

  if (node.type === "directory") {
    return (
      <div>
        <button
          type="button"
          className="tree-item tree-dir"
          style={{ paddingLeft: `${0.5 + depth * 0.75}rem` }}
          onClick={() => setExpanded((e) => !e)}
        >
          <span className="tree-icon">{expanded ? "▾" : "▸"}</span>
          <span>{node.name}</span>
        </button>
        {expanded &&
          node.children?.map((child) => (
            <TreeNode
              key={child.path}
              node={child}
              selectedPath={selectedPath}
              onSelectFile={onSelectFile}
              depth={depth + 1}
            />
          ))}
      </div>
    );
  }

  return (
    <button
      type="button"
      className={`tree-item tree-file ${selectedPath === node.path ? "tree-selected" : ""}`}
      style={{ paddingLeft: `${1.15 + depth * 0.75}rem` }}
      onClick={() => onSelectFile(node.path)}
    >
      <span>{node.name}</span>
    </button>
  );
}

export function FileExplorer({ files, selectedPath, onSelectFile }: FileExplorerProps) {
  return (
    <div className="file-explorer">
      {files.length === 0 ? (
        <div className="explorer-empty">No files loaded. Select or add a project.</div>
      ) : (
        files.map((node) => (
          <TreeNode
            key={node.path}
            node={node}
            selectedPath={selectedPath}
            onSelectFile={onSelectFile}
            depth={0}
          />
        ))
      )}
    </div>
  );
}
