import type { Metadata } from "next";
import type { ReactNode } from "react";
import { BuildStamp } from "@/components/BuildStamp";
import { getStampInfo } from "@/lib/queries";
import "./globals.css";

export const metadata: Metadata = {
  title: "SiteGate · ตรวจอุปกรณ์ความปลอดภัยหน้าประตูไซต์",
  description: "ระบบตรวจอุปกรณ์ความปลอดภัยหน้าประตูไซต์ก่อสร้าง",
};

export const dynamic = "force-dynamic";

export default function RootLayout({ children }: { children: ReactNode }) {
  const initialStamp = getStampInfo();

  return (
    <html lang="th">
      <body>
        <div className="app-shell">{children}</div>
        <BuildStamp initialStamp={initialStamp} />
      </body>
    </html>
  );
}
