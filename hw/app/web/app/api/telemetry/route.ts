import { NextResponse } from "next/server";
import { requireApiAuth } from "@/lib/auth";
import { migrate } from "@/lib/db";
import { getTelemetry } from "@/lib/dispatcher";

export async function GET(): Promise<NextResponse> {
  const auth = await requireApiAuth("/telemetry", "admin");
  if ("response" in auth) return auth.response;

  await migrate();
  const telemetry = await getTelemetry();
  return NextResponse.json(telemetry, { status: 200 });
}
