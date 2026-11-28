import { describe, expect, it } from "vitest";

import { buildAskRequest, normalizeChurnResponse } from "./repo-api";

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
