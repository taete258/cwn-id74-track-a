"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";

export function SubmitForm({ unitCode }: { unitCode: string }) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedCount, setSelectedCount] = useState(0);
  const [urgent, setUrgent] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setSuccess("");
    setSubmitting(true);

    try {
      const formData = new FormData();
      const files = fileInputRef.current?.files;
      if (files) {
        for (const file of Array.from(files)) {
          formData.append("files", file);
        }
      }
      formData.append("urgent", urgent ? "true" : "false");

      const res = await fetch("/api/submit", {
        method: "POST",
        body: formData,
      });

      const data = (await res.json().catch(() => ({}))) as {
        error?: string;
        retry_after?: number;
        batch_id?: string;
        count?: number;
      };

      if (!res.ok) {
        const retryHeader = res.headers.get("Retry-After");
        const retrySeconds = data.retry_after ?? (retryHeader ? Number(retryHeader) : undefined);
        if (res.status === 429 && retrySeconds) {
          setError(`คิวงานปกติเต็ม (HTTP 429) · กรุณารอ ${retrySeconds} วินาทีแล้วส่งใหม่ (${data.error ?? "Queue capacity exceeded"})`);
        } else {
          setError(data.error ?? `ส่งชุดไม่สำเร็จ (HTTP ${res.status})`);
        }
        return;
      }

      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      setSelectedCount(0);
      setUrgent(false);
      setSuccess(`ส่งชุดสำเร็จแล้ว (ชุด #${data.batch_id ?? "-"} · ${data.count ?? 0} รายการ)`);
    } catch {
      setError("ไม่สามารถส่งข้อมูลไปยังเซิร์ฟเวอร์ได้");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="card" style={{ maxWidth: 680 }}>
      <div className="page-header" style={{ marginBottom: "1rem" }}>
        <div>
          <h1 className="page-title">ส่งชุดภาพตรวจอุปกรณ์ ({unitCode})</h1>
          <p className="page-subtitle">
            ชุดปกติส่งได้ 1–30 ภาพ · งานด่วน (ทีมยืนรอหน้าประตู) ส่งได้ 1–5 ภาพ · รองรับ JPG/PNG ไม่เกิน 5 MB ต่อภาพ
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit} noValidate>
        <div className="field-group">
          <label htmlFor="submit-files" className="field-label">
            เลือกไฟล์ภาพ
          </label>
          <input
            ref={fileInputRef}
            id="submit-files"
            data-testid="submit-files"
            className="input"
            type="file"
            multiple
            accept=".jpg,.jpeg,.png,image/jpeg,image/png"
            onChange={(event) => {
              setSelectedCount(event.target.files?.length ?? 0);
              setError("");
            }}
          />
          <span className="page-subtitle">
            เลือกแล้ว {selectedCount} ไฟล์
          </span>
        </div>

        <div className="field-group">
          <label htmlFor="submit-urgent" className="checkbox-row">
            <input
              id="submit-urgent"
              data-testid="submit-urgent"
              type="checkbox"
              checked={urgent}
              onChange={(event) => setUrgent(event.target.checked)}
            />
            <span>ส่งเป็นงานด่วน (ทีมยืนรอเข้าพื้นที่หน้าประตู)</span>
          </label>
        </div>

        {error ? (
          <div className="alert-box alert-error" data-testid="submit-error" role="alert">
            {error}
          </div>
        ) : null}

        {success ? (
          <div className="alert-box alert-success" role="status">
            {success}{" "}
            <Link href="/results" style={{ textDecoration: "underline", fontWeight: 700 }}>
              ดูผลการตรวจ
            </Link>
          </div>
        ) : null}

        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
          <button
            type="submit"
            data-testid="submit-send"
            className="btn btn-primary"
            disabled={submitting}
          >
            {submitting ? "กำลังส่ง..." : "ส่งชุดภาพ"}
          </button>
          <Link href="/results" className="btn btn-secondary">
            ไปหน้าผลการตรวจ
          </Link>
        </div>
      </form>
    </section>
  );
}
