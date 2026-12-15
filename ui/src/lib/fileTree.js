export function buildFileTree(filesMap) {
  const root = { name: "", path: "", type: "dir", children: [] };
  const dirs = { "": root };

  const paths = Object.keys(filesMap || {}).sort((a, b) => a.localeCompare(b));
  for (const fullPath of paths) {
    const parts = fullPath.split("/").filter(Boolean);
    let currentPath = "";
    for (let i = 0; i < parts.length; i += 1) {
      const part = parts[i];
      const isFile = i === parts.length - 1;
      const nextPath = currentPath ? `${currentPath}/${part}` : part;
      const parent = dirs[currentPath];

      if (isFile) {
        parent.children.push({ name: part, path: fullPath, type: "file" });
      } else if (!dirs[nextPath]) {
        const dirNode = { name: part, path: nextPath, type: "dir", children: [] };
        dirs[nextPath] = dirNode;
        parent.children.push(dirNode);
      }
      currentPath = nextPath;
    }
  }

  function sortNode(node) {
    if (!node.children) return;
    node.children.sort((a, b) => {
      if (a.type !== b.type) return a.type === "dir" ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    node.children.forEach(sortNode);
  }
  sortNode(root);
  return root.children;
}

export function parseFilesMetadata(filesJsonStr) {
  if (!filesJsonStr) return {};
  try {
    const arr = typeof filesJsonStr === "string" ? JSON.parse(filesJsonStr) : filesJsonStr;
    if (!Array.isArray(arr)) return {};
    const map = {};
    for (const item of arr) {
      if (item && typeof item.path === "string") {
        map[item.path] = { sha256: item.sha256 || "", size: item.size || 0 };
      }
    }
    return map;
  } catch {
    return {};
  }
}

export function isTestFilePath(path) {
  return /(^|\/)test_[^/]+\.py$/i.test(path) || /(^|\/)tests\//i.test(path);
}

export function detectLanguage(path) {
  const lower = (path || "").toLowerCase();
  if (lower.endsWith(".py")) return "python";
  if (lower.endsWith(".md")) return "markdown";
  if (lower.endsWith(".json")) return "json";
  if (lower.endsWith(".yml") || lower.endsWith(".yaml")) return "yaml";
  if (lower.endsWith(".toml")) return "toml";
  if (lower.endsWith(".sh") || lower.endsWith(".bash")) return "bash";
  if (lower.endsWith(".js") || lower.endsWith(".jsx")) return "jsx";
  if (lower.endsWith(".css")) return "css";
  if (lower.endsWith(".html")) return "markup";
  return "text";
}
