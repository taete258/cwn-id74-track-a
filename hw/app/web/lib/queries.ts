import { readFileSync } from "node:fs";
import path from "node:path";
import type { AuthUser } from "./auth";
import { migrate, query } from "./db";
import { CSV_COLUMNS, formatRate, isRed, okRateTenths } from "./rules";

export function getUploadRoot(): string {
  return path.resolve(process.env.UPLOAD_DIR ?? path.join(process.cwd(), "uploads"));
}

export type ResultRow = {
  id: string;
  batch_id: string;
  item_no: number;
  unit_code: string;
  filename: string;
  urgent: boolean;
  status: string;
  original_status: string | null;
  seq: number | null;
  attempts: number;
  raw: unknown;
  answer: { P: number; NH: number; NM: number; NV: number } | null;
  upstream: string | null;
  request_id: string | null;
  last_error: string | null;
  created_at: string;
  finished_at: string | null;
};

export async function getResultsForUser(
  user: AuthUser,
  options: { actionOnly?: boolean } = {},
): Promise<ResultRow[]> {
  await migrate();
  const conditions: string[] = [];
  const params: unknown[] = [];

  if (user.role === "staff") {
    params.push(user.unit_code ?? "");
    conditions.push(`b.unit_code = $${params.length}`);
  }
  if (options.actionOnly) {
    conditions.push("i.status IN ('ALERT', 'WARN')");
  }

  const whereClause = conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";
  const orderClause = options.actionOnly
    ? "ORDER BY CASE i.status WHEN 'ALERT' THEN 1 WHEN 'WARN' THEN 2 ELSE 3 END, i.id DESC"
    : "ORDER BY i.id DESC";

  const result = await query<{
    id: string;
    batch_id: string;
    item_no: number;
    unit_code: string;
    filename: string;
    urgent: boolean;
    status: string;
    original_status: string | null;
    seq: number | null;
    attempts: number;
    raw: unknown;
    answer: { P: number; NH: number; NM: number; NV: number } | null;
    upstream: string | null;
    request_id: string | null;
    last_error: string | null;
    created_at: Date | string;
    finished_at: Date | string | null;
  }>(
    `SELECT i.id::text AS id, i.batch_id::text AS batch_id, i.item_no, b.unit_code,
            i.filename, i.urgent, i.status, i.original_status, i.seq, i.attempts,
            i.raw, i.answer, i.upstream, i.request_id, i.last_error,
            i.created_at, i.finished_at
     FROM items i
     JOIN batches b ON b.id = i.batch_id
     ${whereClause}
     ${orderClause}`,
    params,
  );

  return result.rows.map((row) => ({
    ...row,
    created_at: new Date(row.created_at).toISOString(),
    finished_at: row.finished_at ? new Date(row.finished_at).toISOString() : null,
  }));
}

export async function getItemImageRecord(itemId: string): Promise<{
  id: string;
  filename: string;
  storage_path: string;
  unit_code: string;
} | null> {
  await migrate();
  const result = await query<{
    id: string;
    filename: string;
    storage_path: string;
    unit_code: string;
  }>(
    `SELECT i.id::text AS id, i.filename, i.storage_path, b.unit_code
     FROM items i
     JOIN batches b ON b.id = i.batch_id
     WHERE i.id = $1`,
    [itemId],
  );
  return result.rows[0] ?? null;
}

export function getBangkokToday(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Bangkok",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function isValidDateString(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(value);
}

export type ReportRow = {
  date: string;
  unit: string;
  unit_name: string;
  total: number;
  ok: number;
  warn: number;
  alert: number;
  invalid: number;
  error: number;
  ok_rate: string;
  alert_red: boolean;
};

export async function getDailyReport(dateStr: string): Promise<ReportRow[]> {
  await migrate();
  const result = await query<{
    unit: string;
    unit_name: string;
    total: string;
    ok: string;
    warn: string;
    alert: string;
    invalid: string;
    error: string;
  }>(
    `SELECT u.code AS unit, u.name AS unit_name,
            count(i.id)::text AS total,
            count(*) FILTER (WHERE i.status = 'OK')::text AS ok,
            count(*) FILTER (WHERE i.status = 'WARN')::text AS warn,
            count(*) FILTER (WHERE i.status = 'ALERT')::text AS alert,
            count(*) FILTER (WHERE i.status = 'INVALID')::text AS invalid,
            count(*) FILTER (WHERE i.status = 'ERROR')::text AS error
     FROM units u
     LEFT JOIN batches b ON b.unit_code = u.code
     LEFT JOIN items i ON i.batch_id = b.id
       AND (i.created_at AT TIME ZONE 'Asia/Bangkok')::date = $1::date
       AND i.status NOT IN ('QUEUED', 'PROCESSING')
     GROUP BY u.code, u.name
     ORDER BY u.code ASC`,
    [dateStr],
  );

  return result.rows.map((row) => {
    const total = Number(row.total);
    const ok = Number(row.ok);
    const warn = Number(row.warn);
    const alert = Number(row.alert);
    const invalid = Number(row.invalid);
    const error = Number(row.error);
    const tenths = okRateTenths(ok, warn, alert);
    return {
      date: dateStr,
      unit: row.unit,
      unit_name: row.unit_name,
      total,
      ok,
      warn,
      alert,
      invalid,
      error,
      ok_rate: formatRate(tenths),
      alert_red: isRed(tenths),
    };
  });
}

function escapeCsvCell(value: string | number): string {
  const str = String(value);
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function formatReportCsv(rows: ReportRow[]): string {
  const header = CSV_COLUMNS.join(",");
  const lines = rows.map((row) =>
    [
      row.date,
      row.unit,
      row.total,
      row.ok,
      row.warn,
      row.alert,
      row.invalid,
      row.error,
      row.ok_rate,
    ].map(escapeCsvCell).join(","),
  );
  return `${[header, ...lines].join("\n")}\n`;
}

let cachedCommit: string | undefined;

function readShortCommit(): string {
  const envCommit = process.env.GIT_COMMIT?.trim();
  if (envCommit) return envCommit.slice(0, 7);
  if (cachedCommit) return cachedCommit;

  const gitDirs = ["/repo-git", path.resolve(process.cwd(), ".git"), path.resolve(process.cwd(), "..", ".git")];
  for (const gitDir of gitDirs) {
    try {
      const head = readFileSync(path.join(gitDir, "HEAD"), "utf8").trim();
      if (head.startsWith("ref: ")) {
        const refPath = head.slice(5).trim();
        try {
          const sha = readFileSync(path.join(gitDir, refPath), "utf8").trim();
          if (sha) {
            cachedCommit = sha.slice(0, 7);
            return cachedCommit;
          }
        } catch {
          const packed = readFileSync(path.join(gitDir, "packed-refs"), "utf8");
          const match = packed
            .split(/\r?\n/)
            .find((line) => !line.startsWith("#") && line.endsWith(` ${refPath}`));
          if (match) {
            cachedCommit = match.split(" ")[0].slice(0, 7);
            return cachedCommit;
          }
        }
      } else if (/^[0-9a-f]{7,40}$/i.test(head)) {
        cachedCommit = head.slice(0, 7);
        return cachedCommit;
      }
    } catch {
      // Try next candidate git directory.
    }
  }
  return "unknown";
}

export type StampInfo = {
  tag: string;
  mode: string;
  commit: string;
  utc_time: string;
  instance_id: string | null;
};

export function getStampInfo(): StampInfo {
  const rawInstance = process.env.VAST_INSTANCE_ID?.trim();
  return {
    tag: process.env.STUDENT_TAG?.trim() || "hw-74a-6q9pct",
    mode: process.env.AI_MODE?.trim() || "mock",
    commit: readShortCommit(),
    utc_time: new Date().toISOString(),
    instance_id: rawInstance || null,
  };
}
