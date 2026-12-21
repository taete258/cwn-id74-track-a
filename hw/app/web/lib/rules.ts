/** Pure business rules shared by the SiteGate web app and dispatcher. */

const bugMode = process.env.BUG_MODE === "1";

export type Counts = { P: number; NH: number; NM: number; NV: number };
export type Status = "INVALID" | "ALERT" | "WARN" | "OK";

const isCount = (value: number): boolean => Number.isSafeInteger(value) && value >= 0;

export function evaluateStatus({ P, NH, NM, NV }: Counts): Status {
  if (![P, NH, NM, NV].every(isCount)) return "INVALID";

  // R4 takes precedence over all detection warnings.
  if (P === 0 || P >= (bugMode ? 17 : 16)) return "INVALID";
  if (NH >= 1 || NM >= 2) return "ALERT";
  if (NV >= 1 && (bugMode ? NV * 100 >= 50 * P : NV * 100 > 50 * P)) return "ALERT";
  if (NM === 1 || NV >= 1) return "WARN";
  return "OK";
}

export function validateBatch(n: number, urgent: boolean): boolean {
  if (!Number.isSafeInteger(n) || n < 1 || n > 30 || typeof urgent !== "boolean") return false;
  return !urgent || n <= (bugMode ? 6 : 5);
}

export const MAX_IMAGE_BYTES = 5_242_880;

export function validateImage({ name, mime, size }: { name: string; mime: string; size: number }): boolean {
  if (typeof name !== "string" || typeof mime !== "string" || !Number.isSafeInteger(size)) return false;
  if (size < 0 || size > MAX_IMAGE_BYTES) return false;
  const extension = name.trim().toLowerCase().split(".").pop();
  return (extension === "jpg" || extension === "jpeg") && mime.toLowerCase() === "image/jpeg"
    || extension === "png" && mime.toLowerCase() === "image/png";
}

/** Return null when admitted; otherwise return the Retry-After delay in seconds. */
export function admission(pending: number, n: number, urgent: boolean): number | null {
  if (urgent || !Number.isSafeInteger(pending) || !Number.isSafeInteger(n)) return null;
  const excess = pending + n - 200;
  if (excess <= 0) return null;
  return Math.max(60, Math.ceil(excess / 8) * 60);
}

/** True means take an urgent item; false means take a normal item or no item. */
export function pickUrgent(urgentWaiting: boolean, normalWaiting: boolean, streak: number): boolean {
  return urgentWaiting && (!normalWaiting || streak < 4);
}

export const MAX_ATTEMPTS = 3;

export function validateReason(text: string): boolean {
  return typeof text === "string" && [...text.trim()].length >= 10;
}

/** Rate in tenths of a percent, rounded half up; null means no rated items. */
export function okRateTenths(ok: number, warn: number, alert: number): number | null {
  if (![ok, warn, alert].every(isCount)) return null;
  const denominator = BigInt(ok) + BigInt(warn) + BigInt(alert);
  if (denominator === 0n) return null;
  const numerator = BigInt(ok) * 1000n;
  return Number((2n * numerator + denominator) / (2n * denominator));
}

export function formatRate(tenths: number | null): string {
  if (tenths === null) return "NA";
  if (!Number.isSafeInteger(tenths) || tenths < 0) return "NA";
  return `${Math.floor(tenths / 10)}.${tenths % 10}`;
}

export function isRed(tenths: number | null): boolean {
  return tenths !== null && tenths < 900;
}

export const CSV_COLUMNS = ["date", "unit", "total", "ok", "warn", "alert", "invalid", "error", "ok_rate"] as const;

export type Role = "staff" | "reviewer" | "admin";

export function canAccess(role: string, page: string): boolean {
  switch (role) {
    case "staff":
      return page === "/submit" || page === "/results";
    case "reviewer":
      return page === "/results" || page === "/report";
    case "admin":
      return page === "/telemetry";
    default:
      return false;
  }
}
