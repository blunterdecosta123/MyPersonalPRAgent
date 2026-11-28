export type ChurnPoint = {
  date: string;
  additions: number;
  deletions: number;
};

export type AskRequestBody = {
  repo_id: number;
  query: string;
  top_k: number;
  thread_id?: string;
};

export function buildAskRequest(
  repositoryId: string,
  query: string,
  threadId: string,
): AskRequestBody {
  return {
    repo_id: Number(repositoryId),
    query,
    top_k: 5,
    ...(threadId ? { thread_id: threadId } : {}),
  };
}

export function normalizeChurnResponse(payload: unknown): ChurnPoint[] {
  if (typeof payload !== "object" || payload === null || !("data" in payload)) {
    return [];
  }

  const rows = payload.data;
  if (!Array.isArray(rows)) return [];

  return rows
    .filter((row): row is Record<string, unknown> => typeof row === "object" && row !== null)
    .map((row) => ({
      date: String(row.date ?? "").slice(0, 10),
      additions: Number(row.additions ?? 0),
      deletions: Number(row.deletions ?? 0),
    }));
}
