import { describe, expect, it } from "vitest";

import { buildAskRequest, normalizeChurnResponse, normalizeHotspotResponse } from "./repo-api";

describe("buildAskRequest", () => {
  it("converts the repository id and omits an empty thread id", () => {
    expect(buildAskRequest("42", "find a method", "")).toEqual({
      repo_id: 42,
      query: "find a method",
      top_k: 5,
    });
  });

  it("keeps an existing conversation thread id", () => {
    expect(buildAskRequest("42", "follow up", "thread-1").thread_id).toBe("thread-1");
  });
});

describe("normalizeChurnResponse", () => {
  it("normalizes date timestamps and numeric values from the API", () => {
    expect(normalizeChurnResponse({
      data: [{ date: "2026-11-28T00:00:00Z", additions: "7", deletions: 3 }],
    })).toEqual([{ date: "2026-11-28", additions: 7, deletions: 3 }]);
  });

  it("returns an empty series for malformed or missing data", () => {
    expect(normalizeChurnResponse(null)).toEqual([]);
    expect(normalizeChurnResponse({ data: "not-an-array" })).toEqual([]);
  });
});

describe("normalizeHotspotResponse", () => {
  it("normalizes ranked file churn and co-change pairs", () => {
    expect(normalizeHotspotResponse({
      files: [{ filename: "src/A.java", commit_count: "4", additions: "12", deletions: 3, changes: 15 }],
      co_changes: [{ file_a: "src/A.java", file_b: "src/B.java", shared_commits: "2" }],
    })).toEqual({
      files: [{ filename: "src/A.java", commit_count: 4, additions: 12, deletions: 3, changes: 15 }],
      co_changes: [{ file_a: "src/A.java", file_b: "src/B.java", shared_commits: 2 }],
    });
  });

  it("returns empty results for malformed payloads", () => {
    expect(normalizeHotspotResponse(null)).toEqual({ files: [], co_changes: [] });
  });
});
