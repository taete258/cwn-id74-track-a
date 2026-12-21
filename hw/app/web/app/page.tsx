import { redirect } from "next/navigation";
import { getSessionUser } from "@/lib/auth";
import type { Role } from "@/lib/rules";

export const dynamic = "force-dynamic";

function landingPathForRole(role: Role): string {
  switch (role) {
    case "staff":
      return "/submit";
    case "reviewer":
      return "/results";
    case "admin":
      return "/telemetry";
  }
}

export default async function HomePage() {
  const user = await getSessionUser();
  if (!user) {
    redirect("/login");
  }
  redirect(landingPathForRole(user.role));
}
