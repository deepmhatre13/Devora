import React, { useState } from "react";
import { ChevronDown, ChevronRight, FileCode, Folder } from "lucide-react";
import { buildFileTree, isTestFilePath } from "../lib/fileTree.js";

function TreeNode({ node, depth, selectedPath, onSelect, filter }) {
  const [open, setOpen] = useState(true);

  if (node.type === "dir") {
    const visibleChildren = node.children.filter(
      (c) => c.type === "dir" || !filter || c.path.toLowerCase().includes(filter.toLowerCase())
    );
    if (filter && visibleChildren.length === 0) return null;

    return (
      <div role="treeitem" aria-expanded={open}>
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "6px",
            width: "100%",
            padding: "5px 6px",
            paddingLeft: `${depth * 12 + 6}px`,
            border: "none",
            background: "transparent",
            color: "var(--text)",
            fontSize: "13px",
            cursor: "pointer",
            textAlign: "left",
          }}
        >
          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          <Folder size={14} color="var(--brand-forest)" />
          <span className="mono">{node.name}</span>
        </button>
        {open && (
          <div role="group">
            {visibleChildren.map((child) => (
              <TreeNode
                key={child.path}
                node={child}
                depth={depth + 1}
                selectedPath={selectedPath}
                onSelect={onSelect}
                filter={filter}
              />
            ))}
          </div>
        )}
      </div>
    );
  }

  if (filter && !node.path.toLowerCase().includes(filter.toLowerCase())) {
    return null;
  }

  const active = node.path === selectedPath;
  const isTest = isTestFilePath(node.path);

  return (
    <button
      type="button"
      role="treeitem"
      aria-selected={active}
      onClick={() => onSelect(node.path)}
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "6px",
        width: "100%",
        padding: "5px 8px",
        paddingLeft: `${depth * 12 + 18}px`,
        border: "none",
        borderRadius: "4px",
        background: active ? "var(--surface-mint-strong)" : "transparent",
        color: active ? "var(--text-forest)" : "var(--text)",
        fontWeight: active ? 600 : 400,
        fontSize: "13px",
        cursor: "pointer",
        textAlign: "left",
      }}
    >
      <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", minWidth: 0 }}>
        <FileCode size={14} aria-hidden="true" />
        <span className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
          {node.name}
        </span>
      </span>
      {isTest && (
        <span
          style={{
            fontSize: "10px",
            padding: "1px 5px",
            borderRadius: "4px",
            background: "var(--surface-muted)",
            border: "1px solid var(--border)",
            color: "var(--text-secondary)",
          }}
        >
          test
        </span>
      )}
    </button>
  );
}

export function FileExplorer({ files, selectedPath, onSelect }) {
  const [filter, setFilter] = useState("");
  const tree = buildFileTree(files);

  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-panel)", padding: "8px", background: "var(--surface-muted)" }}>
      <input
        type="search"
        aria-label="Filter files"
        placeholder="Filter files..."
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        style={{
          width: "100%",
          padding: "6px 8px",
          marginBottom: "8px",
          border: "1px solid var(--border-control)",
          borderRadius: "var(--radius-control)",
          fontSize: "12px",
          background: "var(--bg)",
        }}
      />
      <div role="tree" aria-label="Generated files">
        {tree.map((node) => (
          <TreeNode
            key={node.path}
            node={node}
            depth={0}
            selectedPath={selectedPath}
            onSelect={onSelect}
            filter={filter}
          />
        ))}
      </div>
    </div>
  );
}
