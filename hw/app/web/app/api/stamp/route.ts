import { NextResponse } from "next/server";
import { getStampInfo } from "@/lib/queries";

export async function GET(): Promise<NextResponse> {
  return NextResponse.json(getStampInfo(), { status: 200 });
}
