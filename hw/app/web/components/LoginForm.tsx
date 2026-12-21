"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { Role } from "@/lib/rules";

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

export function LoginForm() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setSubmitting(true);

    try {
      const res = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        error?: string;
        user?: { role: Role };
      };
      if (!res.ok || !data.user) {
        setError(data.error ? `เข้าสู่ระบบไม่สำเร็จ: ${data.error}` : "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง");
        return;
      }
      router.push(landingPathForRole(data.user.role));
      router.refresh();
    } catch {
      setError("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้ กรุณาลองใหม่อีกครั้ง");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="login-shell">
      <section className="card login-card" aria-labelledby="login-heading">
        <div className="login-brand">
          <img src="/logo.png" alt="SiteGate" className="login-logo" />
          <div>
            <h1 id="login-heading" className="page-title">
              เข้าสู่ระบบ SiteGate
            </h1>
            <p className="page-subtitle">ระบบตรวจอุปกรณ์ความปลอดภัยหน้าประตูไซต์</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} noValidate>
          <div className="field-group">
            <label htmlFor="login-username" className="field-label">
              ชื่อผู้ใช้
            </label>
            <input
              id="login-username"
              data-testid="login-username"
              className="input"
              type="text"
              autoComplete="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="เช่น staff1, reviewer1, admin1"
            />
          </div>

          <div className="field-group">
            <label htmlFor="login-password" className="field-label">
              รหัสผ่าน
            </label>
            <input
              id="login-password"
              data-testid="login-password"
              className="input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="กรอกรหัสผ่าน"
            />
          </div>

          {error ? (
            <div className="alert-box alert-error" data-testid="login-error" role="alert">
              {error}
            </div>
          ) : null}

          <button
            type="submit"
            data-testid="login-submit"
            className="btn btn-primary"
            style={{ width: "100%" }}
            disabled={submitting}
          >
            {submitting ? "กำลังเข้าสู่ระบบ..." : "เข้าสู่ระบบ"}
          </button>
        </form>
      </section>
    </main>
  );
}
