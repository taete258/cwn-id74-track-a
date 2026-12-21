import { NextResponse } from "next/server";
import { migrate, query } from "@/lib/db";

export async function GET(): Promise<NextResponse> {
  try {
    await migrate();
    await query("SELECT 1");
    return NextResponse.json({ status: "ok" }, { status: 200 });
  } catch {
    return NextResponse.json({ status: "error" }, { status: 503 });
  }
}
