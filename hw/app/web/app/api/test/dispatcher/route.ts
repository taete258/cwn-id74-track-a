import { NextResponse } from "next/server";
import { isTestApiAuthorized } from "@/lib/auth";
import { migrate } from "@/lib/db";
import { setPaused } from "@/lib/dispatcher";

export async function POST(request: Request): Promise<NextResponse> {
  if (!isTestApiAuthorized(request)) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  if (typeof body !== "object" || body === null || typeof (body as { paused?: unknown }).paused !== "boolean") {
    return NextResponse.json({ error: "paused must be a boolean" }, { status: 400 });
  }

  const paused = (body as { paused: boolean }).paused;
  await migrate();
  await setPaused(paused);
  return NextResponse.json({ ok: true, paused }, { status: 200 });
}
