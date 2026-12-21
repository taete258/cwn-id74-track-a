"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { ResultRow } from "@/lib/queries";
import type { Role, Status } from "@/lib/rules";

const STATUS_LABELS: Record<string, string> = {
  QUEUED: "รอคิว",
  PROCESSING: "กำลังตรวจ",
  OK: "ปกติ",
  WARN: "เตือน",
  ALERT: "ต้องจัดการทันที",
  INVALID: "ใช้ไม่ได้",
  ERROR: "ผิดพลาด",
};

const OVERRIDE_OPTIONS: Array<{ value: Status; label: string }> = [
  { value: "OK", label: "OK · ปกติ" },
  { value: "WARN", label: "WARN · เตือน" },
  { value: "ALERT", label: "ALERT · ต้องจัดการทันที" },
  { value: "INVALID", label: "INVALID · ใช้ไม่ได้" },
];

const DECIDED_STATUSES = new Set(["OK", "WARN", "ALERT", "INVALID"]);

export function ResultsView({
  initialItems,
  role,
}: {
  initialItems: ResultRow[];
  role: Role;
}) {
  const [items, setItems] = useState<ResultRow[]>(initialItems);
  const [actionOnly, setActionOnly] = useState(false);
  const [loading, setLoading] = useState(false);

  const [overrideTarget, setOverrideTarget] = useState<ResultRow | null>(null);
  const [overrideStatus, setOverrideStatus] = useState<Status>("OK");
  const [overrideReason, setOverrideReason] = useState("");
  const [overrideError, setOverrideError] = useState("");
  const [overrideSubmitting, setOverrideSubmitting] = useState(false);

  const fetchResults = useCallback(async (onlyAction: boolean) => {
    const qs = onlyAction ? "?filter=action" : "";
    const res = await fetch(`/api/results${qs}`, { cache: "no-store" });
    if (!res.ok) return;
    const data = (await res.json()) as { items?: ResultRow[] };
    if (Array.isArray(data.items)) {
      setItems(data.items);
    }
  }, []);

  const hasPending = items.some(
    (item) => item.status === "QUEUED" || item.status === "PROCESSING",
  );

  useEffect(() => {
    if (!hasPending) return;
    const timer = setInterval(() => {
      void fetchResults(actionOnly);
    }, 1000);
    return () => clearInterval(timer);
  }, [hasPending, actionOnly, fetchResults]);

  useEffect(() => {
    if (!overrideTarget) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOverrideTarget(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [overrideTarget]);

  const handleToggleFilter = async (checked: boolean) => {
    setActionOnly(checked);
    setLoading(true);
    try {
      await fetchResults(checked);
    } finally {
      setLoading(false);
    }
  };

  const openOverrideDialog = (row: ResultRow) => {
    setOverrideTarget(row);
    const initialStatus = DECIDED_STATUSES.has(row.status) ? (row.status as Status) : "OK";
    setOverrideStatus(initialStatus);
    setOverrideReason("");
    setOverrideError("");
  };

  const handleOverrideSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!overrideTarget) return;
    setOverrideError("");
    setOverrideSubmitting(true);

    try {
      const res = await fetch(`/api/results/${overrideTarget.id}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: overrideStatus,
          reason: overrideReason,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        setOverrideError(data.error ?? `ไม่สามารถแก้ผลได้ (HTTP ${res.status})`);
        return;
      }
      setOverrideTarget(null);
      await fetchResults(actionOnly);
    } catch {
      setOverrideError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้");
    } finally {
      setOverrideSubmitting(false);
    }
  };

  return (
    <section>
      <div className="page-header">
        <div>
          <h1 className="page-title">ผลการตรวจอุปกรณ์ความปลอดภัย</h1>
          <p className="page-subtitle">
            แสดงทั้งหมด {items.length} รายการ (ไม่แบ่งหน้า)
            {hasPending ? " · มีงานค้าง อัปเดตอัตโนมัติทุก 1 วินาที" : ""}
          </p>
        </div>

        <div className="toolbar" style={{ marginBottom: 0 }}>
          <label htmlFor="filter-action-only" className="checkbox-row card" style={{ padding: "0.5rem 0.85rem" }}>
            <input
              id="filter-action-only"
              type="checkbox"
              checked={actionOnly}
              onChange={(event) => void handleToggleFilter(event.target.checked)}
            />
            <span>ต้องจัดการก่อน (ALERT / WARN)</span>
          </label>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void fetchResults(actionOnly)}
            disabled={loading}
          >
            {loading ? "กำลังโหลด..." : "รีเฟรช"}
          </button>
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>ภาพ</th>
              <th>ไฟล์</th>
              <th>ไซต์</th>
              <th>ความเร่งด่วน</th>
              <th>ลำดับ (seq)</th>
              <th>ครั้งที่ลอง</th>
              <th>สถานะ</th>
              <th>ผลตรวจ (P / NH / NM / NV)</th>
              <th>upstream</th>
              <th>request_id</th>
              {role === "reviewer" ? <th>จัดการ</th> : null}
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={role === "reviewer" ? 11 : 10} style={{ textAlign: "center", padding: "2rem" }}>
                  ยังไม่มีรายการผลการตรวจ
                </td>
              </tr>
            ) : (
              items.map((row) => {
                const canOverride = role === "reviewer" && DECIDED_STATUSES.has(row.status);
                return (
                  <tr
                    key={row.id}
                    data-testid="result-row"
                    data-item={row.filename}
                    data-unit={row.unit_code}
                    data-urgent={row.urgent ? "true" : "false"}
                    data-status={row.status}
                    data-original-status={row.original_status ?? ""}
                    data-seq={row.seq !== null ? String(row.seq) : ""}
                    data-attempts={String(row.attempts)}
                    data-upstream={row.upstream ?? ""}
                    data-request-id={row.request_id ?? ""}
                  >
                    <td>
                      <img
                        src={`/api/results/${row.id}/image`}
                        alt={row.filename}
                        className="thumb-img"
                        loading="lazy"
                      />
                    </td>
                    <td className="mono">{row.filename}</td>
                    <td>{row.unit_code}</td>
                    <td>
                      <span className={`urgent-badge ${row.urgent ? "urgent-yes" : "urgent-no"}`}>
                        {row.urgent ? "ด่วน" : "ปกติ"}
                      </span>
                    </td>
                    <td className="mono">{row.seq ?? "-"}</td>
                    <td className="mono">{row.attempts}</td>
                    <td>
                      <span className={`status-badge status-${row.status}`}>
                        {row.status} · {STATUS_LABELS[row.status] ?? row.status}
                      </span>
                      {row.original_status && row.original_status !== row.status ? (
                        <div className="page-subtitle" style={{ fontSize: "0.78rem" }}>
                          เดิม: {row.original_status}
                        </div>
                      ) : null}
                    </td>
                    <td className="mono">
                      {row.answer
                        ? `P=${row.answer.P} NH=${row.answer.NH} NM=${row.answer.NM} NV=${row.answer.NV}`
                        : row.last_error || "-"}
                    </td>
                    <td className="mono">{row.upstream ?? "-"}</td>
                    <td className="mono">{row.request_id ?? "-"}</td>
                    {role === "reviewer" ? (
                      <td>
                        {canOverride ? (
                          <button
                            type="button"
                            data-testid="override-open"
                            className="btn btn-secondary btn-sm"
                            onClick={() => openOverrideDialog(row)}
                          >
                            แก้ผล
                          </button>
                        ) : (
                          "-"
                        )}
                      </td>
                    ) : null}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {overrideTarget ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="override-dialog-title"
        >
          <div className="modal-card">
            <h2 id="override-dialog-title" className="page-title" style={{ fontSize: "1.2rem" }}>
              แก้สถานะรายการ #{overrideTarget.id}
            </h2>
            <p className="page-subtitle" style={{ marginBottom: "1rem" }}>
              ไฟล์: <span className="mono">{overrideTarget.filename}</span> · สถานะปัจจุบัน: {overrideTarget.status}
            </p>

            <form onSubmit={handleOverrideSubmit} noValidate>
              <div className="field-group">
                <label htmlFor="override-status" className="field-label">
                  สถานะใหม่
                </label>
                <select
                  id="override-status"
                  data-testid="override-status"
                  className="select"
                  value={overrideStatus}
                  onChange={(event) => setOverrideStatus(event.target.value as Status)}
                >
                  {OVERRIDE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field-group">
                <label htmlFor="override-reason" className="field-label">
                  เหตุผลการแก้ไข (อย่างน้อย 10 ตัวอักษร)
                </label>
                <textarea
                  id="override-reason"
                  data-testid="override-reason"
                  className="textarea"
                  rows={3}
                  value={overrideReason}
                  onChange={(event) => setOverrideReason(event.target.value)}
                  placeholder="ระบุเหตุผลการแก้ไขอย่างน้อย 10 ตัวอักษร"
                />
              </div>

              {overrideError ? (
                <div className="alert-box alert-error" data-testid="override-error" role="alert">
                  {overrideError}
                </div>
              ) : null}

              <div className="modal-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setOverrideTarget(null)}
                  disabled={overrideSubmitting}
                >
                  ยกเลิก
                </button>
                <button
                  type="submit"
                  data-testid="override-submit"
                  className="btn btn-primary"
                  disabled={overrideSubmitting}
                >
                  {overrideSubmitting ? "กำลังบันทึก..." : "บันทึกการแก้ไข"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </section>
  );
}
