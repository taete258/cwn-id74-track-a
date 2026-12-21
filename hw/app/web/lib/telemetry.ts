import type { PoolClient } from "pg";
import { query } from "./db";

export type UpstreamTelemetry = {
  upstream: string;
  count: number;
  state: "up" | "down";
  last_ok_at: string | null;
  last_fail_at: string | null;
};

export type Telemetry = {
  pending: number;
  upstreams: UpstreamTelemetry[];
};

export type RemoteUpstream = {
  upstream: string;
  count: number;
  last_ok_at: string | null;
  last_fail_at: string | null;
};

const STALE_AFTER_MS = 30_000;

export function splitUpstreamHeader(header: string | null): string[] {
  if (!header) return [];
  return header.split(",").map((entry) => entry.trim()).filter(Boolean);
}

function timeValue(value: string | null): number | null {
  if (!value) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

export function applyUpstreamState(
  entries: RemoteUpstream[],
  now = Date.now(),
): UpstreamTelemetry[] {
  const parsed = entries.map((entry) => ({
    ...entry,
    lastOk: timeValue(entry.last_ok_at),
    lastFail: timeValue(entry.last_fail_at),
  }));
  const anotherIsRecent = (upstream: string): boolean => parsed.some((entry) =>
    entry.upstream !== upstream && entry.lastOk !== null && now - entry.lastOk <= STALE_AFTER_MS
      && (entry.lastFail === null || entry.lastOk > entry.lastFail),
  );

  return parsed.map((entry) => {
    const lastOk = entry.lastOk;
    const lastFail = entry.lastFail;
    const mostRecentFailed = lastFail !== null && (lastOk === null || lastFail >= lastOk);
    const staleWhilePeerActive = lastOk === null
      ? anotherIsRecent(entry.upstream)
      : now - lastOk > STALE_AFTER_MS && anotherIsRecent(entry.upstream);
    return {
      upstream: entry.upstream,
      count: entry.count,
      state: (mostRecentFailed || staleWhilePeerActive ? "down" : "up") as "up" | "down",
      last_ok_at: entry.last_ok_at,
      last_fail_at: entry.last_fail_at,
    };
  }).sort((a, b) => a.upstream.localeCompare(b.upstream));
}

/** Persist the real NGINX X-Upstream path for a mock-mode HTTP response. */
export async function recordMockResponse(
  client: PoolClient,
  header: string | null,
  success: boolean,
): Promise<void> {
  const upstreams = splitUpstreamHeader(header);
  if (upstreams.length === 0) return;
  const responderIndex = success ? upstreams.length - 1 : -1;
  for (let index = 0; index < upstreams.length; index += 1) {
    const upstream = upstreams[index];
    const answered = index === responderIndex;
    await client.query(
      `INSERT INTO upstream_stats (upstream, answers, last_answer_at, last_failed)
       VALUES ($1, $2, now(), $3)
       ON CONFLICT (upstream) DO UPDATE SET
         answers = upstream_stats.answers + EXCLUDED.answers,
         last_answer_at = EXCLUDED.last_answer_at,
         last_failed = EXCLUDED.last_failed`,
      [upstream, answered ? 1 : 0, !answered],
    );
  }
}

function portOf(upstream: string): string | null {
  const match = /:(\d+)$/.exec(upstream.trim());
  return match?.[1] ?? null;
}

export function aggregateByPort(entries: RemoteUpstream[]): RemoteUpstream[] {
  const grouped = new Map<string, RemoteUpstream>();
  for (const entry of entries) {
    const port = portOf(entry.upstream);
    const key = port ?? entry.upstream;
    const current = grouped.get(key);
    if (!current) {
      grouped.set(key, { ...entry });
      continue;
    }
    current.count += entry.count;
    const currentOk = timeValue(current.last_ok_at);
    const incomingOk = timeValue(entry.last_ok_at);
    if (incomingOk !== null && (currentOk === null || incomingOk > currentOk)) current.last_ok_at = entry.last_ok_at;
    const currentFail = timeValue(current.last_fail_at);
    const incomingFail = timeValue(entry.last_fail_at);
    if (incomingFail !== null && (currentFail === null || incomingFail > currentFail)) current.last_fail_at = entry.last_fail_at;
  }
  return [...grouped.values()].sort((a, b) => {
    const portA = Number(portOf(a.upstream) ?? 0);
    const portB = Number(portOf(b.upstream) ?? 0);
    return portA - portB || a.upstream.localeCompare(b.upstream);
  });
}

async function readGpuTelemetry(): Promise<UpstreamTelemetry[]> {
  const endpoint = process.env.TELEMETRY_URL;
  if (!endpoint) return [];
  try {
    const response = await fetch(endpoint, { signal: AbortSignal.timeout(3_000), cache: "no-store" });
    if (!response.ok) return [];
    const payload: unknown = await response.json();
    if (typeof payload !== "object" || payload === null || !Array.isArray((payload as { upstreams?: unknown }).upstreams)) return [];
    const entries = (payload as { upstreams: unknown[] }).upstreams.flatMap((value): RemoteUpstream[] => {
      if (typeof value !== "object" || value === null) return [];
      const row = value as Record<string, unknown>;
      if (typeof row.upstream !== "string" || !Number.isFinite(row.count) || typeof row.count !== "number") return [];
      return [{
        upstream: row.upstream,
        count: Math.max(0, Math.trunc(row.count)),
        last_ok_at: typeof row.last_ok_at === "string" ? row.last_ok_at : null,
        last_fail_at: typeof row.last_fail_at === "string" ? row.last_fail_at : null,
      }];
    });
    return applyUpstreamState(aggregateByPort(entries));
  } catch {
    return [];
  }
}

/** Pending normal work plus per-upstream state for the system status page. */
export async function getTelemetry(): Promise<Telemetry> {
  const pendingResult = await query<{ pending: string }>(
    "SELECT count(*)::text AS pending FROM items WHERE NOT urgent AND status IN ('QUEUED', 'PROCESSING')",
  );
  const pending = Number(pendingResult.rows[0]?.pending ?? 0);
  if ((process.env.AI_MODE ?? "mock") === "gpu") {
    return { pending, upstreams: await readGpuTelemetry() };
  }

  const stats = await query<{ upstream: string; answers: number; last_answer_at: Date | string | null; last_failed: boolean }>(
    "SELECT upstream, answers, last_answer_at, last_failed FROM upstream_stats ORDER BY upstream",
  );
  const now = Date.now();
  const remotes: RemoteUpstream[] = stats.rows.map((row) => ({
    upstream: row.upstream,
    count: Number(row.answers),
    last_ok_at: row.last_failed ? null : row.last_answer_at ? new Date(row.last_answer_at).toISOString() : null,
    last_fail_at: row.last_failed && row.last_answer_at ? new Date(row.last_answer_at).toISOString() : null,
  }));
  return { pending, upstreams: applyUpstreamState(remotes, now) };
}
