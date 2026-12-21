import { NextResponse } from "next/server";
import { requireApiAuth } from "@/lib/auth";
import { getBangkokToday, getDailyReport, isValidDateString } from "@/lib/queries";

export async function GET(request: Request): Promise<NextResponse> {
  const auth = await requireApiAuth("/report", "reviewer");
  if ("response" in auth) return auth.response;

  const { searchParams } = new URL(request.url);
  const requestedDate = searchParams.get("date");
  const dateStr = requestedDate ?? getBangkokToday();
  if (!isValidDateString(dateStr)) {
    return NextResponse.json({ error: "Invalid date format; expected YYYY-MM-DD" }, { status: 400 });
  }

  const rows = await getDailyReport(dateStr);
  return NextResponse.json({ date: dateStr, rows }, { status: 200 });
}
