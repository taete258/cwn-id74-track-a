import { redirect } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { ResultsView } from "@/components/ResultsView";
import { getSessionUser } from "@/lib/auth";
import { getResultsForUser } from "@/lib/queries";
import { canAccess } from "@/lib/rules";

export const dynamic = "force-dynamic";

export default async function ResultsPage() {
  const user = await getSessionUser();
  if (!user || !canAccess(user.role, "/results")) {
    redirect("/login");
  }

  const initialItems = await getResultsForUser(user, { actionOnly: false });

  return (
    <>
      <AppHeader user={user} />
      <main className="main-container">
        <ResultsView initialItems={initialItems} role={user.role} />
      </main>
    </>
  );
}
