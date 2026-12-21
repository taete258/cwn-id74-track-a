import { readFile } from "node:fs/promises";
import path from "node:path";
import type { Counts } from "./rules";

export type AiResult = {
  answer: Counts;
  raw: unknown;
  x_upstream: string | null;
  x_request_id: string | null;
};

export class AiClientError extends Error {
  readonly status: number | null;
  readonly x_upstream: string | null;
  readonly x_request_id: string | null;

  constructor(message: string, options: {
    status?: number | null;
    x_upstream?: string | null;
    x_request_id?: string | null;
    cause?: unknown;
  } = {}) {
    super(message, { cause: options.cause });
    this.name = "AiClientError";
    this.status = options.status ?? null;
    this.x_upstream = options.x_upstream ?? null;
    this.x_request_id = options.x_request_id ?? null;
  }
}

function isCounts(value: unknown): value is Counts {
  if (typeof value !== "object" || value === null) return false;
  const counts = value as Record<string, unknown>;
  return ["P", "NH", "NM", "NV"].every((key) =>
    typeof counts[key] === "number" && Number.isSafeInteger(counts[key]) && (counts[key] as number) >= 0,
  );
}

/** Send one stored image to the configured NGINX endpoint. */
export async function detectImage(storagePath: string, filename: string, attempt: number): Promise<AiResult> {
  const apiKey = process.env.AI_API_KEY;
  if (!apiKey) throw new AiClientError("AI_API_KEY is not configured");
  if (!Number.isSafeInteger(attempt) || attempt < 1 || attempt > 3) {
    throw new AiClientError("X-Attempt must be between 1 and 3");
  }

  const baseUrl = (process.env.AI_BASE_URL ?? "http://nginx:8080").replace(/\/+$/, "");
  const extension = path.extname(filename).toLowerCase();
  const contentType = extension === ".png" ? "image/png" : "image/jpeg";
  let bytes: Buffer;
  try {
    bytes = await readFile(path.resolve(storagePath));
  } catch (error) {
    throw new AiClientError(`Could not read stored image: ${filename}`, { cause: error });
  }

  const form = new FormData();
  form.append("file", new Blob([new Uint8Array(bytes)], { type: contentType }), filename);

  let response: Response;
  try {
    response = await fetch(`${baseUrl}/v1/detect`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "X-Attempt": String(attempt),
      },
      body: form,
      signal: AbortSignal.timeout(60_000),
    });
  } catch (error) {
    throw new AiClientError("AI request failed or timed out", { cause: error });
  }

  const x_upstream = response.headers.get("x-upstream");
  const x_request_id = response.headers.get("x-request-id");
  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.text()).slice(0, 500);
    } catch {
      // The HTTP status and upstream headers are enough to record this attempt.
    }
    throw new AiClientError(`AI returned HTTP ${response.status}${detail ? `: ${detail}` : ""}`, {
      status: response.status,
      x_upstream,
      x_request_id,
    });
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch (error) {
    throw new AiClientError("AI returned invalid JSON", {
      status: response.status,
      x_upstream,
      x_request_id,
      cause: error,
    });
  }
  if (typeof payload !== "object" || payload === null || !isCounts((payload as Record<string, unknown>).answer)
    || !("raw" in payload)) {
    throw new AiClientError("AI response does not match the detection contract", {
      status: response.status,
      x_upstream,
      x_request_id,
    });
  }
  const body = payload as Record<string, unknown>;

  return {
    answer: body.answer as Counts,
    raw: body.raw,
    x_upstream,
    x_request_id,
  };
}
