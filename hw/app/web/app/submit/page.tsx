import { redirect } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { SubmitForm } from "@/components/SubmitForm";
import { getSessionUser } from "@/lib/auth";
import { canAccess } from "@/lib/rules";

export const dynamic = "force-dynamic";

export default async function SubmitPage() {
  const user = await getSessionUser();
  if (!user || !canAccess(user.role, "/submit")) {
    redirect("/login");
  }

  return (
    <>
      <AppHeader user={user} />
      <main className="main-container">
        <SubmitForm unitCode={user.unit_code ?? "-"} />
      </main>
    </>
  );
}
