export type ChurnPoint = {
  date: string;
  additions: number;
  deletions: number;
};

export type HotspotFile = {
  filename: string;
  commit_count: number;
  additions: number;
  deletions: number;
  changes: number;
};

export type CoChange = { file_a: string; file_b: string; shared_commits: number };

export type HotspotResponse = { files: HotspotFile[]; co_changes: CoChange[] };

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

export function normalizeHotspotResponse(payload: unknown): HotspotResponse {
  if (typeof payload !== "object" || payload === null) return { files: [], co_changes: [] };
  const data = payload as { files?: unknown; co_changes?: unknown };
  const files = Array.isArray(data.files)
    ? data.files.filter((row): row is Record<string, unknown> => typeof row === "object" && row !== null)
      .map(row => ({
        filename: String(row.filename ?? ""),
        commit_count: Number(row.commit_count ?? 0),
        additions: Number(row.additions ?? 0),
        deletions: Number(row.deletions ?? 0),
        changes: Number(row.changes ?? 0),
      }))
    : [];
  const co_changes = Array.isArray(data.co_changes)
    ? data.co_changes.filter((row): row is Record<string, unknown> => typeof row === "object" && row !== null)
      .map(row => ({
        file_a: String(row.file_a ?? ""),
        file_b: String(row.file_b ?? ""),
        shared_commits: Number(row.shared_commits ?? 0),
      }))
    : [];
  return { files, co_changes };
}
