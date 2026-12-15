import { describe, expect, it } from "vitest";
import { buildFileTree, parseFilesMetadata } from "./fileTree.js";

describe("fileTree", () => {
  it("builds folder-first sorted tree", () => {
    const tree = buildFileTree({ "main.py": "a", "src/app.py": "b", "README.md": "c" });
    expect(tree[0].type).toBe("dir");
    expect(tree[0].name).toBe("src");
    expect(tree[1].name).toBe("main.py");
    expect(tree[2].name).toBe("README.md");
  });

  it("parses files_json defensively", () => {
    expect(parseFilesMetadata("invalid")).toEqual({});
    expect(parseFilesMetadata('[{"path":"main.py","sha256":"abc","size":10}]')).toEqual({
      "main.py": { sha256: "abc", size: 10 },
    });
  });
});
