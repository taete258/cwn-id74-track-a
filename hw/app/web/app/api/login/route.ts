import { NextResponse } from "next/server";
import { createSession, setSessionCookie } from "@/lib/auth";
import { migrate, query } from "@/lib/db";
import { verifyPassword } from "@/lib/password";
import type { Role } from "@/lib/rules";

export async function POST(request: Request): Promise<NextResponse> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  if (typeof body !== "object" || body === null) {
    return NextResponse.json({ error: "Invalid request body" }, { status: 400 });
  }
  const { username, password } = body as Record<string, unknown>;
  if (typeof username !== "string" || typeof password !== "string" || !username.trim() || !password) {
    return NextResponse.json({ error: "Username and password are required" }, { status: 400 });
  }

  await migrate();
  const result = await query<{
    id: number;
    username: string;
    password_hash: string;
    role: Role;
    unit_code: string | null;
  }>(
    "SELECT id, username, password_hash, role, unit_code FROM users WHERE username = $1",
    [username.trim()],
  );
  const user = result.rows[0];
  if (!user || !(await verifyPassword(password, user.password_hash))) {
    return NextResponse.json({ error: "Invalid username or password" }, { status: 401 });
  }

  const { token, expiresAt } = await createSession(user.id);
  const response = NextResponse.json(
    {
      user: {
        id: user.id,
        username: user.username,
        role: user.role,
        unit_code: user.unit_code,
      },
    },
    { status: 200 },
  );
  setSessionCookie(response, token, expiresAt);
  return response;
}
