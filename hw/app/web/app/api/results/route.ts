import { NextResponse } from "next/server";
import { requireApiAuth } from "@/lib/auth";
import { getResultsForUser } from "@/lib/queries";

export async function GET(request: Request): Promise<NextResponse> {
  const auth = await requireApiAuth("/results");
  if ("response" in auth) return auth.response;

  const { searchParams } = new URL(request.url);
  const actionOnly = searchParams.get("filter") === "action";
  const items = await getResultsForUser(auth.user, { actionOnly });
  return NextResponse.json(
    {
      items,
      user: {
        username: auth.user.username,
        role: auth.user.role,
        unit_code: auth.user.unit_code,
      },
    },
    { status: 200 },
  );
}
