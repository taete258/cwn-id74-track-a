"use client";

import { useState } from "react";
import type { ReportRow } from "@/lib/queries";

export function ReportView({
  initialDate,
  initialRows,
}: {
  initialDate: string;
  initialRows: ReportRow[];
}) {
  const [date, setDate] = useState(initialDate);
  const [rows, setRows] = useState<ReportRow[]>(initialRows);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleDateChange = async (nextDate: string) => {
    setDate(nextDate);
    setError("");
    if (!nextDate) return;
    setLoading(true);
    try {
      const res = await fetch(`/api/report?date=${encodeURIComponent(nextDate)}`, {
        cache: "no-store",
      });
      const data = (await res.json().catch(() => ({}))) as {
        error?: string;
        rows?: ReportRow[];
      };
      if (!res.ok || !Array.isArray(data.rows)) {
        setError(data.error ?? "ไม่สามารถโหลดรายงานได้");
        return;
      }
      setRows(data.rows);
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section>
      <div className="page-header">
        <div>
          <h1 className="page-title">รายงานรายวันต่อหน่วยงาน</h1>
          <p className="page-subtitle">
            นับตามเวลาไทย (Asia/Bangkok) · อัตราปกติต่ำกว่า 90.0% แสดงสีแดง
          </p>
        </div>

        <div className="toolbar" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <label htmlFor="report-date" className="field-label" style={{ whiteSpace: "nowrap" }}>
              วันที่:
            </label>
            <input
              id="report-date"
              data-testid="report-date"
              className="input"
              type="date"
              value={date}
              onChange={(event) => void handleDateChange(event.target.value)}
            />
          </div>
          <a
            href={`/api/report/csv?date=${encodeURIComponent(date)}`}
            download={`sitegate-report-${date}.csv`}
            data-testid="report-export-csv"
            className="btn btn-primary"
          >
            ดาวน์โหลด CSV
          </a>
        </div>
      </div>

      {error ? (
        <div className="alert-box alert-error" role="alert">
          {error}
        </div>
      ) : null}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>หน่วยงาน</th>
              <th>ชื่อไซต์</th>
              <th>ทั้งหมด (total)</th>
              <th>OK</th>
              <th>WARN</th>
              <th>ALERT</th>
              <th>INVALID</th>
              <th>ERROR</th>
              <th>อัตราปกติ (%)</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={9} style={{ textAlign: "center", padding: "1.5rem" }}>
                  กำลังโหลดรายงาน...
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={9} style={{ textAlign: "center", padding: "1.5rem" }}>
                  ไม่มีข้อมูลรายงานสำหรับวันที่เลือก
                </td>
              </tr>
            ) : (
              rows.map((row) => (
                <tr
                  key={row.unit}
                  data-testid="report-row"
                  data-unit={row.unit}
                  data-ok-rate={row.ok_rate}
                  data-alert={row.alert_red ? "red" : "none"}
                  data-total={String(row.total)}
                  data-n-ok={String(row.ok)}
                  data-n-warn={String(row.warn)}
                  data-n-alert={String(row.alert)}
                  data-n-invalid={String(row.invalid)}
                  data-n-error={String(row.error)}
                  className={row.alert_red ? "row-alert-red" : undefined}
                >
                  <td className="mono" style={{ fontWeight: 700 }}>{row.unit}</td>
                  <td>{row.unit_name}</td>
                  <td className="mono">{row.total}</td>
                  <td className="mono">{row.ok}</td>
                  <td className="mono">{row.warn}</td>
                  <td className="mono">{row.alert}</td>
                  <td className="mono">{row.invalid}</td>
                  <td className="mono">{row.error}</td>
                  <td className="mono" style={{ fontWeight: 700 }}>
                    {row.ok_rate === "NA" ? "NA" : `${row.ok_rate}%`}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
