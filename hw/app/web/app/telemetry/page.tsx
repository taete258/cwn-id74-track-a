import { redirect } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { TelemetryView } from "@/components/TelemetryView";
import { getSessionUser } from "@/lib/auth";
import { getTelemetry } from "@/lib/dispatcher";
import { canAccess } from "@/lib/rules";

export const dynamic = "force-dynamic";

export default async function TelemetryPage() {
  const user = await getSessionUser();
  if (!user || !canAccess(user.role, "/telemetry")) {
    redirect("/login");
  }

  const initialTelemetry = await getTelemetry();

  return (
    <>
      <AppHeader user={user} />
      <main className="main-container">
        <TelemetryView initialTelemetry={initialTelemetry} />
      </main>
    </>
  );
}
