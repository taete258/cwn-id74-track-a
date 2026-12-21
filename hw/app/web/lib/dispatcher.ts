import { setTimeout as delay } from "node:timers/promises";
import { detectImage, AiClientError } from "./ai-client";
import { tx } from "./db";
import { MAX_ATTEMPTS, evaluateStatus, pickUrgent, type Counts } from "./rules";
import { recordMockResponse } from "./telemetry";

export { getTelemetry } from "./telemetry";

type ClaimedItem = {
  id: string;
  filename: string;
  storage_path: string;
  seq: number;
  attempts: number;
  epoch: number;
};

type AttemptToken = {
  attempt: number;
  filename: string;
  storage_path: string;
};

type DispatcherGlobal = typeof globalThis & {
  sitegateDispatcherStart?: Promise<void>;
};

const globalForDispatcher = globalThis as DispatcherGlobal;
const IDLE_POLL_MS = 100;
const RETRY_DELAY_MS = 250;

/** Startup policy used for PROCESSING rows left behind by a crashed process. */
export function recoveryStatus(attempts: number): "QUEUED" | "ERROR" {
  return attempts < MAX_ATTEMPTS ? "QUEUED" : "ERROR";
}

/** Attempts are durably reserved before a request is sent. */
export function canStartAttempt(attempts: number): boolean {
  return Number.isSafeInteger(attempts) && attempts >= 0 && attempts < MAX_ATTEMPTS;
}

async function recoverProcessing(): Promise<void> {
  await tx(async (client) => {
    await client.query("SELECT id FROM dispatcher_state WHERE id = 1 FOR UPDATE");
    await client.query(
      `UPDATE items SET status = 'QUEUED'
       WHERE status = 'PROCESSING' AND attempts < $1`,
      [MAX_ATTEMPTS],
    );
    await client.query(
      `UPDATE items SET status = 'ERROR',
         last_error = COALESCE(last_error, 'dispatcher restarted after maximum attempts'),
         finished_at = now()
       WHERE status = 'PROCESSING' AND attempts >= $1`,
      [MAX_ATTEMPTS],
    );
  });
}

async function claimNext(): Promise<ClaimedItem | null> {
  return tx(async (client) => {
    const stateResult = await client.query<{
      paused: boolean;
      urgent_streak: number;
      next_seq: number;
      epoch: number;
    }>("SELECT paused, urgent_streak, next_seq, epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE");
    const state = stateResult.rows[0];
    if (!state || state.paused) return null;

    const waiting = await client.query<{ urgent: boolean; n: string }>(
      "SELECT urgent, count(*)::text AS n FROM items WHERE status = 'QUEUED' GROUP BY urgent",
    );
    const counts = new Map(waiting.rows.map((row) => [row.urgent, Number(row.n)]));
    const hasUrgent = (counts.get(true) ?? 0) > 0;
    const hasNormal = (counts.get(false) ?? 0) > 0;
    if (!hasUrgent && !hasNormal) return null;
    const urgent = pickUrgent(hasUrgent, hasNormal, state.urgent_streak);
    const selected = await client.query<{
      id: string;
      filename: string;
      storage_path: string;
      seq: number | null;
      attempts: number;
    }>(
      `SELECT id, filename, storage_path, seq, attempts FROM items
       WHERE status = 'QUEUED' AND urgent = $1 ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED`,
      [urgent],
    );
    const item = selected.rows[0];
    if (!item) return null;

    const seq = item.seq ?? state.next_seq;
    const marked = await client.query<{ id: string }>(
      `UPDATE items SET status = 'PROCESSING', seq = COALESCE(seq, $2)
       WHERE id = $1 AND status = 'QUEUED' RETURNING id`,
      [item.id, seq],
    );
    if (marked.rowCount !== 1) return null;
    await client.query(
      `UPDATE dispatcher_state SET
         next_seq = CASE WHEN $1 THEN next_seq + 1 ELSE next_seq END,
         urgent_streak = CASE WHEN $2 THEN urgent_streak + 1 ELSE 0 END
       WHERE id = 1`,
      [item.seq === null, urgent],
    );
    return {
      id: item.id,
      filename: item.filename,
      storage_path: item.storage_path,
      seq,
      attempts: item.attempts,
      epoch: state.epoch,
    };
  });
}

async function reserveAttempt(item: ClaimedItem): Promise<AttemptToken | null> {
  return tx(async (client) => {
    const stateResult = await client.query<{ paused: boolean; epoch: number }>(
      "SELECT paused, epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE",
    );
    const state = stateResult.rows[0];
    if (!state || state.paused || state.epoch !== item.epoch) return null;
    const result = await client.query<{
      filename: string;
      storage_path: string;
      attempts: number;
    }>(
      `UPDATE items SET attempts = attempts + 1
       WHERE id = $1 AND status = 'PROCESSING' AND attempts < $2
       RETURNING filename, storage_path, attempts`,
      [item.id, MAX_ATTEMPTS],
    );
    const row = result.rows[0];
    return row ? { attempt: row.attempts, filename: row.filename, storage_path: row.storage_path } : null;
  });
}

type AttemptResponse = {
  ok: boolean;
  answer?: Counts;
  raw?: unknown;
  x_upstream: string | null;
  x_request_id: string | null;
  error?: string;
};

async function saveAttempt(item: ClaimedItem, response: AttemptResponse): Promise<boolean> {
  return tx(async (client) => {
    const stateResult = await client.query<{ paused: boolean; epoch: number }>(
      "SELECT paused, epoch FROM dispatcher_state WHERE id = 1 FOR UPDATE",
    );
    const state = stateResult.rows[0];
    if (!state || state.paused || state.epoch !== item.epoch) return false;

    const itemResult = await client.query<{ status: string }>(
      "SELECT status FROM items WHERE id = $1 FOR UPDATE",
      [item.id],
    );
    if (itemResult.rows[0]?.status !== "PROCESSING") return false;

    if ((process.env.AI_MODE ?? "mock") === "mock") {
      await recordMockResponse(client, response.x_upstream, response.ok);
    }

    if (response.ok && response.answer) {
      const status = evaluateStatus(response.answer);
      const result = await client.query(
        `UPDATE items SET raw = $2::jsonb, answer = $3::jsonb,
           status = $4, original_status = COALESCE(original_status, $4),
           upstream = $5, request_id = $6, last_error = NULL, finished_at = now()
         WHERE id = $1 AND status = 'PROCESSING'`,
        [item.id, JSON.stringify(response.raw), JSON.stringify(response.answer), status, response.x_upstream, response.x_request_id],
      );
      return result.rowCount === 1;
    }

    const result = await client.query(
      `UPDATE items SET last_error = $2, upstream = $3, request_id = $4,
         status = CASE WHEN attempts >= $5 THEN 'ERROR' ELSE 'PROCESSING' END,
         finished_at = CASE WHEN attempts >= $5 THEN now() ELSE NULL END
       WHERE id = $1 AND status = 'PROCESSING'`,
      [item.id, response.error ?? "AI request failed", response.x_upstream, response.x_request_id, MAX_ATTEMPTS],
    );
    return result.rowCount === 1;
  });
}

async function processItem(item: ClaimedItem): Promise<void> {
  for (;;) {
    const token = await reserveAttempt(item);
    if (!token) return;
    let response: AttemptResponse;
    try {
      const result = await detectImage(token.storage_path, token.filename, token.attempt);
      response = { ok: true, ...result };
    } catch (error) {
      const clientError = error instanceof AiClientError ? error : null;
      response = {
        ok: false,
        x_upstream: clientError?.x_upstream ?? null,
        x_request_id: clientError?.x_request_id ?? null,
        error: error instanceof Error ? error.message : String(error),
      };
    }

    const saved = await saveAttempt(item, response);
    if (!saved || response.ok || token.attempt >= MAX_ATTEMPTS) return;
    await delay(RETRY_DELAY_MS);
  }
}

async function workerLoop(): Promise<void> {
  for (;;) {
    try {
      const item = await claimNext();
      if (!item) {
        await delay(IDLE_POLL_MS);
        continue;
      }
      await processItem(item);
    } catch {
      await delay(IDLE_POLL_MS);
    }
  }
}

/** Recover durable work and launch workers once for this Node.js process. */
export async function startDispatcher(): Promise<void> {
  if (globalForDispatcher.sitegateDispatcherStart) return globalForDispatcher.sitegateDispatcherStart;
  const start = (async () => {
    await recoverProcessing();
    const configured = Number(process.env.DISPATCHER_WORKERS ?? 8);
    const workerCount = Number.isFinite(configured) ? Math.min(32, Math.max(1, Math.trunc(configured))) : 8;
    for (let index = 0; index < workerCount; index += 1) void workerLoop();
  })();
  globalForDispatcher.sitegateDispatcherStart = start;
  try {
    await start;
  } catch (error) {
    if (globalForDispatcher.sitegateDispatcherStart === start) delete globalForDispatcher.sitegateDispatcherStart;
    throw error;
  }
}

export async function setPaused(paused: boolean): Promise<void> {
  await tx(async (client) => {
    const stateResult = await client.query<{ paused: boolean }>(
      "SELECT paused FROM dispatcher_state WHERE id = 1 FOR UPDATE",
    );
    const current = stateResult.rows[0];
    if (!current || current.paused === paused) return;

    if (!paused) {
      await client.query(
        `UPDATE items SET status = CASE WHEN attempts >= $1 THEN 'ERROR' ELSE 'QUEUED' END,
           last_error = CASE WHEN attempts >= $1 THEN COALESCE(last_error, 'paused at maximum attempts') ELSE last_error END,
           finished_at = CASE WHEN attempts >= $1 THEN now() ELSE NULL END
         WHERE status = 'PROCESSING'`,
        [MAX_ATTEMPTS],
      );
    }
    await client.query(
      "UPDATE dispatcher_state SET paused = $1, epoch = epoch + 1 WHERE id = 1",
      [paused],
    );
  });
}

/** Clear test work and invalidate any in-flight completion from the old epoch. */
export async function resetAll(): Promise<void> {
  await tx(async (client) => {
    await client.query("SELECT id FROM dispatcher_state WHERE id = 1 FOR UPDATE");
    await client.query("DELETE FROM batches");
    await client.query("DELETE FROM upstream_stats");
    await client.query(
      `UPDATE dispatcher_state SET paused = false, urgent_streak = 0,
         next_seq = 1, epoch = epoch + 1 WHERE id = 1`,
    );
  });
}

