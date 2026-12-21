"use client";

import { useEffect, useState } from "react";
import type { StampInfo } from "@/lib/queries";

function formatUtcIso(ms: number): string {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

export function BuildStamp({ initialStamp }: { initialStamp: StampInfo }) {
  const [stamp, setStamp] = useState<StampInfo>(initialStamp);
  const [offsetMs, setOffsetMs] = useState<number>(() => {
    const parsed = Date.parse(initialStamp.utc_time);
    return Number.isFinite(parsed) ? parsed - Date.now() : 0;
  });
  const [utcNow, setUtcNow] = useState<string>(() => {
    const parsed = Date.parse(initialStamp.utc_time);
    return Number.isFinite(parsed) ? formatUtcIso(parsed) : initialStamp.utc_time;
  });

  useEffect(() => {
    let active = true;
    const syncStamp = async () => {
      try {
        const res = await fetch("/api/stamp", { cache: "no-store" });
        if (!res.ok) return;
        const data = (await res.json()) as StampInfo;
        if (!active) return;
        setStamp(data);
        const parsed = Date.parse(data.utc_time);
        if (Number.isFinite(parsed)) {
          setOffsetMs(parsed - Date.now());
          setUtcNow(formatUtcIso(parsed));
        }
      } catch {
        // Keep last known stamp if offline.
      }
    };
    void syncStamp();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const timer = setInterval(() => {
      setUtcNow(formatUtcIso(Date.now() + offsetMs));
    }, 1000);
    return () => clearInterval(timer);
  }, [offsetMs]);

  return (
    <footer className="build-stamp" data-testid="build-stamp" aria-label="ข้อมูลรุ่นระบบ">
      <span>{stamp.tag}</span>
      <span className="build-stamp-sep">|</span>
      <span>{stamp.mode}</span>
      <span className="build-stamp-sep">|</span>
      <span>{stamp.commit}</span>
      <span className="build-stamp-sep">|</span>
      <time dateTime={utcNow}>{utcNow}</time>
      {stamp.instance_id ? (
        <>
          <span className="build-stamp-sep">|</span>
          <span>{stamp.instance_id}</span>
        </>
      ) : null}
    </footer>
  );
}
