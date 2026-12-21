"use client";

import { useCallback, useEffect, useState } from "react";
import type { Telemetry } from "@/lib/telemetry";

export function TelemetryView({ initialTelemetry }: { initialTelemetry: Telemetry }) {
  const [telemetry, setTelemetry] = useState<Telemetry>(initialTelemetry);

  const fetchTelemetry = useCallback(async () => {
    try {
      const res = await fetch("/api/telemetry", { cache: "no-store" });
      if (!res.ok) return;
      const data = (await res.json()) as Telemetry;
      if (typeof data.pending === "number" && Array.isArray(data.upstreams)) {
        setTelemetry(data);
      }
    } catch {
      // Keep last known telemetry on transient error.
    }
  }, []);

  useEffect(() => {
    const timer = setInterval(() => {
      void fetchTelemetry();
    }, 2000);
    return () => clearInterval(timer);
  }, [fetchTelemetry]);

  return (
    <section>
      <div className="page-header">
        <div>
          <h1 className="page-title">สถานะระบบและเครื่องประมวลผล</h1>
          <p className="page-subtitle">อัปเดตอัตโนมัติทุก 2 วินาที</p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => void fetchTelemetry()}
        >
          รีเฟรช
        </button>
      </div>

      <div className="stats-grid">
        <div className="card">
          <div className="page-subtitle">งานค้างในระบบ (QUEUED + PROCESSING)</div>
          <div className="stat-value mono" data-testid="telemetry-pending">
            {telemetry.pending}
          </div>
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Upstream</th>
              <th>สถานะ</th>
              <th>จำนวนคำตอบสำเร็จ</th>
              <th>สำเร็จล่าสุด</th>
              <th>ล้มเหลวล่าสุด</th>
            </tr>
          </thead>
          <tbody>
            {telemetry.upstreams.length === 0 ? (
              <tr>
                <td colSpan={5} style={{ textAlign: "center", padding: "1.5rem" }}>
                  ยังไม่มีข้อมูล upstream
                </td>
              </tr>
            ) : (
              telemetry.upstreams.map((entry) => (
                <tr
                  key={entry.upstream}
                  data-testid="upstream-row"
                  data-upstream={entry.upstream}
                  data-state={entry.state}
                  data-count={String(entry.count)}
                >
                  <td className="mono">{entry.upstream}</td>
                  <td>
                    <span className={`status-badge status-${entry.state}`}>
                      {entry.state.toUpperCase()}
                    </span>
                  </td>
                  <td className="mono">{entry.count}</td>
                  <td className="mono">{entry.last_ok_at ?? "-"}</td>
                  <td className="mono">{entry.last_fail_at ?? "-"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
