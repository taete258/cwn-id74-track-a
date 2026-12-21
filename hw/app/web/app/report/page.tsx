import { redirect } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { ReportView } from "@/components/ReportView";
import { getSessionUser } from "@/lib/auth";
import { getBangkokToday, getDailyReport } from "@/lib/queries";
import { canAccess } from "@/lib/rules";

export const dynamic = "force-dynamic";

export default async function ReportPage() {
  const user = await getSessionUser();
  if (!user || !canAccess(user.role, "/report")) {
    redirect("/login");
  }

  const today = getBangkokToday();
  const initialRows = await getDailyReport(today);

  return (
    <>
      <AppHeader user={user} />
      <main className="main-container">
        <ReportView initialDate={today} initialRows={initialRows} />
      </main>
    </>
  );
}
