import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { migrate, query } from "./db";
import { canAccess, type Role } from "./rules";

export const SESSION_COOKIE_NAME = "sitegate_session";
const SESSION_TTL_SECONDS = 7 * 24 * 60 * 60;

export type AuthUser = {
  id: number;
  username: string;
  role: Role;
  unit_code: string | null;
};

export function hashSessionToken(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}

export async function createSession(userId: number): Promise<{ token: string; expiresAt: Date }> {
  await migrate();
  const token = randomBytes(32).toString("hex");
  const tokenHash = hashSessionToken(token);
  const expiresAt = new Date(Date.now() + SESSION_TTL_SECONDS * 1000);
  await query(
    "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ($1, $2, $3)",
    [tokenHash, userId, expiresAt.toISOString()],
  );
  return { token, expiresAt };
}

export async function deleteSession(token: string): Promise<void> {
  if (!token) return;
  await migrate();
  await query("DELETE FROM sessions WHERE token_hash = $1", [hashSessionToken(token)]);
}

export async function getSessionFromToken(token: string | undefined): Promise<AuthUser | null> {
  if (!token) return null;
  await migrate();
  const result = await query<{
    id: number;
    username: string;
    role: Role;
    unit_code: string | null;
  }>(
    `SELECT u.id, u.username, u.role, u.unit_code
     FROM sessions s
     JOIN users u ON u.id = s.user_id
     WHERE s.token_hash = $1 AND s.expires_at > now()`,
    [hashSessionToken(token)],
  );
  return result.rows[0] ?? null;
}

export async function getSessionUser(): Promise<AuthUser | null> {
  const cookieStore = await cookies();
  const token = cookieStore.get(SESSION_COOKIE_NAME)?.value;
  return getSessionFromToken(token);
}

export function setSessionCookie(response: NextResponse, token: string, expiresAt: Date): void {
  response.cookies.set(SESSION_COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    expires: expiresAt,
    secure: process.env.COOKIE_SECURE === "1",
  });
}

export function clearSessionCookie(response: NextResponse): void {
  response.cookies.set(SESSION_COOKIE_NAME, "", {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    maxAge: 0,
    secure: process.env.COOKIE_SECURE === "1",
  });
}

export async function requireApiAuth(
  page: string,
  requiredRole?: Role,
): Promise<{ user: AuthUser } | { response: NextResponse }> {
  const user = await getSessionUser();
  if (!user) {
    return { response: NextResponse.json({ error: "Unauthorized" }, { status: 401 }) };
  }
  if (!canAccess(user.role, page) || (requiredRole && user.role !== requiredRole)) {
    return { response: NextResponse.json({ error: "Forbidden" }, { status: 403 }) };
  }
  return { user };
}

export function isTestApiAuthorized(request: Request): boolean {
  if (process.env.ENABLE_TEST_API !== "1") return false;
  const expected = process.env.TEST_KEY ?? "";
  const provided = request.headers.get("x-test-key") ?? "";
  if (!expected || !provided) return false;
  const expectedBuf = Buffer.from(expected, "utf8");
  const providedBuf = Buffer.from(provided, "utf8");
  if (expectedBuf.length !== providedBuf.length) return false;
  return timingSafeEqual(expectedBuf, providedBuf);
}
