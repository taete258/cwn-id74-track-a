# Test Report · SiteGate (แทร็ก A ข้อ 7)

ป้ายเครื่อง `hw-74a-6q9pct` · รันตาม [TEST-PLAN.md](TEST-PLAN.md) (72 TC หลังตรวจไขว้) · เว็บโหมดจำลอง `BUG_MODE=0` commit `9defa98` (จาก `build-stamp`) · Playwright 1.66.1 Chromium · 1 worker · รอบที่นับผล: 2026-12-21 10:48:30Z ใช้เวลา 7.5 นาที

- ผลดิบ: [evidence/runs/run-bug0.json](evidence/runs/run-bug0.json) (Playwright JSON) · [run-bug0.txt](evidence/runs/run-bug0.txt) (ผลแบบ list) · ขนาด GIF: [gif-sizes.txt](evidence/runs/gif-sizes.txt)
- สคริปต์: [e2e/](e2e/) (`specs/01-rules` · `02-common` · `03-system`) · รันซ้ำ: `cd hw/test/e2e && npm i && npx playwright test && bash to-gif.sh`
- GIF: `hw/evidence/gif/TC-*.gif` 72 ไฟล์ รวม 30.6 MB · ใหญ่สุด 2.81 MB (TC-SYS-3) · ยาวสุด 19.0 วินาที (TC-SYS-4 อัดจาก 58 วินาทีด้วยการเร่ง ×3.06 ไม่ตัดทิ้ง) · ทุกไฟล์จบด้วยการ์ดผล PASS/FAIL ของข้อนั้น

## 1. สรุป

| | จำนวน |
|---|---:|
| Test Case ในแผน | 72 |
| รันแล้ว | 72 |
| ผ่าน | **72** |
| ไม่ผ่าน | 0 |
| P1 ผ่าน | 58 / 58 |

## 2. เทียบ Exit Criteria

| # | เกณฑ์ | ผล | ผ่าน |
|---|---|---|---|
| EC-1 | รัน 72 จาก 72 | 72 จาก 72 | ✅ |
| EC-2 | ผ่าน ≥ 95% และ P1 ผ่าน 100% | 100% · P1 58/58 | ✅ |
| EC-3 | ข้อบกพร่องรุนแรงสูงที่เปิดอยู่ = 0 | 0 (ไม่พบเว็บผิด) | ✅ |
| EC-4 | `BUG_MODE=1` จับได้ ≥ 3 จาก 3 | 3 จาก 3 · ดู [BUG-HUNT.md](BUG-HUNT.md) | ✅ |
| EC-5 | GIF 72 ไฟล์ · ≤ 3 MB · ≤ 20 วินาที | 72 ไฟล์ · สูงสุด 2.81 MB · 19.0 วินาที | ✅ |

## 3. ข้อที่ไม่ผ่านระหว่างทาง และการจัดสาเหตุ

รอบที่นับผลผ่านทุกข้อ · ก่อนหน้านั้นมีข้อไม่ผ่าน 3 ครั้ง ทุกครั้งเป็น **สคริปต์ผิด** ไม่มี **เว็บผิด** หรือ **แผนผิด**

| ครั้ง | TC | อาการ | สาเหตุ | ประเภท | การแก้ |
|---|---|---|---|---|---|
| 1 | (สำรวจ CH-3) | `data-seq` เรียงตามเวลาส่ง ไม่ใช่ 4 : 1 | สคริปต์สำรวจส่ง header `X-Test-Key` ผิดรูป API ทดสอบจึงไม่หยุด Dispatcher | สคริปต์ผิด | แก้ header · ทุก TC ตรวจคำตอบ `{"ok":true}` ของ API ทดสอบ (`helpers.ts` `testApi`) |
| 2 | TC-R1-2 · TC-MOCK-2 (รอบลอง) | `Expected: 200 · Received: 201` | สคริปต์คาดรหัส 200 แต่ API ส่งชุดตอบ 201 Created ซึ่งถูกต้อง | สคริปต์ผิด | `expectAccepted()` รับ 201 |
| 3 | TC-SYS-3 (รอบลอง) | ชุดที่ 8 ได้ `429` | สคริปต์ส่ง 300 รายการรวดเดียว คิวปกติเกิน 200 เว็บจึงปฏิเสธตาม G6 ถูกต้อง | สคริปต์ผิด | รอให้แต่ละชุดได้ผลก่อนส่งชุดถัดไป (แผนข้อ TC-SYS-3 ระบุแล้ว) |

## 4. ผลรายข้อ

GIF อยู่ที่ `hw/evidence/gif/` · เวลาเป็นวินาทีของ Playwright (ไม่รวมการแปลง GIF)

| TC | สิ่งที่ทดสอบ | ผล | วินาที | GIF | หมายเหตุ |
|---|---|---|---:|---|---|
| `TC-R1-1` | p5_nh0_nm0_nv0.jpg → OK | ผ่าน | 5.1 | [TC-R1-1.gif](../evidence/gif/TC-R1-1.gif) |  |
| `TC-R1-2` | p5_nh1_nm0_nv0.jpg → ALERT | ผ่าน | 5.0 | [TC-R1-2.gif](../evidence/gif/TC-R1-2.gif) |  |
| `TC-R1-3` | p5_nh2_nm0_nv0.jpg → ALERT | ผ่าน | 5.0 | [TC-R1-3.gif](../evidence/gif/TC-R1-3.gif) |  |
| `TC-R2-1` | p5_nh0_nm0_nv0.jpg → OK | ผ่าน | 5.0 | [TC-R2-1.gif](../evidence/gif/TC-R2-1.gif) |  |
| `TC-R2-2` | p5_nh0_nm1_nv0.jpg → WARN | ผ่าน | 5.0 | [TC-R2-2.gif](../evidence/gif/TC-R2-2.gif) |  |
| `TC-R2-3` | p5_nh0_nm2_nv0.jpg → ALERT | ผ่าน | 5.0 | [TC-R2-3.gif](../evidence/gif/TC-R2-3.gif) |  |
| `TC-R2-4` | p5_nh0_nm3_nv0.jpg → ALERT | ผ่าน | 5.0 | [TC-R2-4.gif](../evidence/gif/TC-R2-4.gif) |  |
| `TC-R3-1` | p4_nh0_nm0_nv1.jpg → WARN | ผ่าน | 5.0 | [TC-R3-1.gif](../evidence/gif/TC-R3-1.gif) |  |
| `TC-R3-2` | p4_nh0_nm0_nv2.jpg → WARN | ผ่าน | 5.0 | [TC-R3-2.gif](../evidence/gif/TC-R3-2.gif) |  |
| `TC-R3-3` | p4_nh0_nm0_nv3.jpg → ALERT | ผ่าน | 5.0 | [TC-R3-3.gif](../evidence/gif/TC-R3-3.gif) |  |
| `TC-R4-1` | p0_nh0_nm0_nv0.jpg → INVALID | ผ่าน | 5.0 | [TC-R4-1.gif](../evidence/gif/TC-R4-1.gif) |  |
| `TC-R4-2` | p1_nh0_nm0_nv0.jpg → OK | ผ่าน | 5.0 | [TC-R4-2.gif](../evidence/gif/TC-R4-2.gif) |  |
| `TC-R4-3` | p2_nh0_nm0_nv0.jpg → OK | ผ่าน | 5.0 | [TC-R4-3.gif](../evidence/gif/TC-R4-3.gif) |  |
| `TC-R4-4` | p15_nh0_nm0_nv0.jpg → OK | ผ่าน | 5.0 | [TC-R4-4.gif](../evidence/gif/TC-R4-4.gif) |  |
| `TC-R4-5` | p16_nh0_nm0_nv0.jpg → INVALID | ผ่าน | 5.0 | [TC-R4-5.gif](../evidence/gif/TC-R4-5.gif) |  |
| `TC-R4-6` | p17_nh0_nm0_nv0.jpg → INVALID | ผ่าน | 5.0 | [TC-R4-6.gif](../evidence/gif/TC-R4-6.gif) |  |
| `TC-PRI-1` | p16_nh1_nm0_nv0.jpg → INVALID | ผ่าน | 5.0 | [TC-PRI-1.gif](../evidence/gif/TC-PRI-1.gif) |  |
| `TC-MOCK-1` | gate.jpg → OK | ผ่าน | 5.0 | [TC-MOCK-1.gif](../evidence/gif/TC-MOCK-1.gif) |  |
| `TC-PRI-2` | p5_nh0_nm1_nv3.jpg → ALERT | ผ่าน | 5.0 | [TC-PRI-2.gif](../evidence/gif/TC-PRI-2.gif) |  |
| `TC-MOCK-2` | p6_nh0_nm1_nv3_a.jpg → WARN | ผ่าน | 5.0 | [TC-MOCK-2.gif](../evidence/gif/TC-MOCK-2.gif) |  |
| `TC-G1-1` | empty batch → rejected, 0 rows | ผ่าน | 3.9 | [TC-G1-1.gif](../evidence/gif/TC-G1-1.gif) |  |
| `TC-G1-2` | 1 then 2 files → accepted, 3 rows | ผ่าน | 5.0 | [TC-G1-2.gif](../evidence/gif/TC-G1-2.gif) |  |
| `TC-G1-3` | 29 then 30 files → accepted, 59 rows | ผ่าน | 6.1 | [TC-G1-3.gif](../evidence/gif/TC-G1-3.gif) |  |
| `TC-G1-4` | 31 files → rejected, 0 rows | ผ่าน | 3.9 | [TC-G1-4.gif](../evidence/gif/TC-G1-4.gif) |  |
| `TC-G2-1` | p5_nh0_nm0_nv0_big.jpg 5242879 bytes → accepted | ผ่าน | 5.2 | [TC-G2-1.gif](../evidence/gif/TC-G2-1.gif) |  |
| `TC-G2-2` | p5_nh0_nm0_nv0_max.jpg 5242880 bytes → accepted | ผ่าน | 5.1 | [TC-G2-2.gif](../evidence/gif/TC-G2-2.gif) |  |
| `TC-G2-5` | p5_nh0_nm0_nv0_max.png 5242880 bytes → accepted | ผ่าน | 5.1 | [TC-G2-5.gif](../evidence/gif/TC-G2-5.gif) |  |
| `TC-G2-3` | p5_nh0_nm0_nv0_over.jpg (5242881 bytes) + 1 normal → whole batch rejected | ผ่าน | 4.1 | [TC-G2-3.gif](../evidence/gif/TC-G2-3.gif) |  |
| `TC-G2-4` | note.txt (242 bytes) + 1 normal → whole batch rejected | ผ่าน | 3.9 | [TC-G2-4.gif](../evidence/gif/TC-G2-4.gif) |  |
| `TC-G2-6` | p5_nh0_nm0_nv0_over.png (5242881 bytes) + 1 normal → whole batch rejected | ผ่าน | 4.1 | [TC-G2-6.gif](../evidence/gif/TC-G2-6.gif) |  |
| `TC-G3-1` | urgent 4 → accepted, data-urgent=true | ผ่าน | 5.0 | [TC-G3-1.gif](../evidence/gif/TC-G3-1.gif) |  |
| `TC-G3-2` | urgent 5 → accepted, data-urgent=true | ผ่าน | 5.0 | [TC-G3-2.gif](../evidence/gif/TC-G3-2.gif) |  |
| `TC-G3-3` | urgent 6 → rejected, 0 rows | ผ่าน | 3.9 | [TC-G3-3.gif](../evidence/gif/TC-G3-3.gif) |  |
| `TC-G4-1` | normal 10 + urgent 5+5 while paused → UUUUNUUUUNUUNNNNNNNN | ผ่าน | 5.2 | [TC-G4-1.gif](../evidence/gif/TC-G4-1.gif) |  |
| `TC-G4-2` | urgent 5+5 only while paused → seq 1-10 urgent in received order | ผ่าน | 5.1 | [TC-G4-2.gif](../evidence/gif/TC-G4-2.gif) |  |
| `TC-G5-1` | case_fail2.jpg → OK after 3 attempts | ผ่าน | 6.0 | [TC-G5-1.gif](../evidence/gif/TC-G5-1.gif) |  |
| `TC-G5-2` | case_poison.jpg + 2 normal → ERROR/3, others OK | ผ่าน | 6.0 | [TC-G5-2.gif](../evidence/gif/TC-G5-2.gif) |  |
| `TC-G6-1` | paused, 199 normal queued → all accepted | ผ่าน | 4.4 | [TC-G6-1.gif](../evidence/gif/TC-G6-1.gif) |  |
| `TC-G6-2` | 199 queued + 1 → accepted (200) | ผ่าน | 4.6 | [TC-G6-2.gif](../evidence/gif/TC-G6-2.gif) |  |
| `TC-G6-3` | 200 queued + 1 → 429 Retry-After 60 | ผ่าน | 4.5 | [TC-G6-3.gif](../evidence/gif/TC-G6-3.gif) |  |
| `TC-G6-4` | 200 queued + 9 → 429 Retry-After 120 | ผ่าน | 4.5 | [TC-G6-4.gif](../evidence/gif/TC-G6-4.gif) |  |
| `TC-G6-5` | 200 queued + urgent 5 → accepted (urgent not counted) | ผ่าน | 4.6 | [TC-G6-5.gif](../evidence/gif/TC-G6-5.gif) |  |
| `TC-G8-1` | reason 9 chars → rejected, status unchanged | ผ่าน | 5.2 | [TC-G8-1.gif](../evidence/gif/TC-G8-1.gif) |  |
| `TC-G8-2` | reason 10 chars → accepted | ผ่าน | 5.2 | [TC-G8-2.gif](../evidence/gif/TC-G8-2.gif) |  |
| `TC-G8-3` | reason 11 chars, then override again → original kept, 2 history rows | ผ่าน | 6.6 | [TC-G8-3.gif](../evidence/gif/TC-G8-3.gif) |  |
| `TC-G8-4` | 9 chars + 5 trailing spaces → rejected | ผ่าน | 5.2 | [TC-G8-4.gif](../evidence/gif/TC-G8-4.gif) |  |
| `TC-G8-5` | staff1 override API → 403, no override button | ผ่าน | 6.2 | [TC-G8-5.gif](../evidence/gif/TC-G8-5.gif) |  |
| `TC-G9-1` | INVALID 2 → NA | ผ่าน | 5.1 | [TC-G9-1.gif](../evidence/gif/TC-G9-1.gif) |  |
| `TC-G9-2` | OK 9 + WARN 1 + INVALID 3 → 90.0 | ผ่าน | 5.1 | [TC-G9-2.gif](../evidence/gif/TC-G9-2.gif) |  |
| `TC-G9-4` | OK 1 + WARN 15 → 6.3 | ผ่าน | 5.1 | [TC-G9-4.gif](../evidence/gif/TC-G9-4.gif) |  |
| `TC-G10-1` | OK 62 + WARN 7 → 89.9 red | ผ่าน | 6.3 | [TC-G10-1.gif](../evidence/gif/TC-G10-1.gif) |  |
| `TC-G10-2` | OK 9 + WARN 1 → 90.0 none | ผ่าน | 5.1 | [TC-G10-2.gif](../evidence/gif/TC-G10-2.gif) |  |
| `TC-G10-3` | OK 64 + WARN 7 → 90.1 none | ผ่าน | 6.3 | [TC-G10-3.gif](../evidence/gif/TC-G10-3.gif) |  |
| `TC-G9-3` | OK 9 + WARN 1, override 1 OK → ALERT → 80.0 red | ผ่าน | 5.2 | [TC-G9-3.gif](../evidence/gif/TC-G9-3.gif) |  |
| `TC-G9-5` | staff1 OK 2 · staff2 WARN 1 → units not mixed | ผ่าน | 6.3 | [TC-G9-5.gif](../evidence/gif/TC-G9-5.gif) |  |
| `TC-G11-1` | CSV header and numbers match report-row | ผ่าน | 6.4 | [TC-G11-1.gif](../evidence/gif/TC-G11-1.gif) |  |
| `TC-G12-1` | staff2 does not see U1 items | ผ่าน | 5.1 | [TC-G12-1.gif](../evidence/gif/TC-G12-1.gif) |  |
| `TC-G12-2` | admin1 submit and override APIs → 403 | ผ่าน | 6.3 | [TC-G12-2.gif](../evidence/gif/TC-G12-2.gif) |  |
| `TC-G12-3` | staff1 opens /telemetry → /login or 403 | ผ่าน | 3.9 | [TC-G12-3.gif](../evidence/gif/TC-G12-3.gif) |  |
| `TC-G12-4` | landing page per role | ผ่าน | 4.1 | [TC-G12-4.gif](../evidence/gif/TC-G12-4.gif) |  |
| `TC-AUTH-1` | wrong password → stays on /login with error | ผ่าน | 3.9 | [TC-AUTH-1.gif](../evidence/gif/TC-AUTH-1.gif) |  |
| `TC-AUTH-2` | logout → /results sends back to /login | ผ่าน | 3.9 | [TC-AUTH-2.gif](../evidence/gif/TC-AUTH-2.gif) |  |
| `TC-SYS-1` | 30 items final within 60 s on 2 upstreams | ผ่าน | 6.3 | [TC-SYS-1.gif](../evidence/gif/TC-SYS-1.gif) |  |
| `TC-SYS-2` | stop mock-ai-1, wait 10 s, 20 items → no ERROR | ผ่าน | 30.2 | [TC-SYS-2.gif](../evidence/gif/TC-SYS-2.gif) |  |
| `TC-SYS-3` | 300 items → one page, newest first | ผ่าน | 15.8 | [TC-SYS-3.gif](../evidence/gif/TC-SYS-3.gif) |  |
| `TC-SYS-4` | stopped mock-ai-1 shows down, other up, pending back to 0 | ผ่าน | 57.0 | [TC-SYS-4.gif](../evidence/gif/TC-SYS-4.gif) |  |
| `TC-SYS-5` | /api/health ok and build-stamp on every page | ผ่าน | 5.3 | [TC-SYS-5.gif](../evidence/gif/TC-SYS-5.gif) |  |
| `TC-SYS-6` | test API without X-Test-Key → refused, data kept | ผ่าน | 5.1 | [TC-SYS-6.gif](../evidence/gif/TC-SYS-6.gif) |  |
| `TC-SYS-7` | NGINX without key / wrong key → 401, not forwarded | ผ่าน | 5.1 | [TC-SYS-7.gif](../evidence/gif/TC-SYS-7.gif) |  |
| `TC-SYS-8` | items survive restart of web and db | ผ่าน | 5.4 | [TC-SYS-8.gif](../evidence/gif/TC-SYS-8.gif) |  |
| `TC-FLT-1` | action-only filter → ALERT then WARN | ผ่าน | 5.0 | [TC-FLT-1.gif](../evidence/gif/TC-FLT-1.gif) |  |
| `TC-MODEL-1` | model-card hashes and 82 hidden predictions per model | ผ่าน | 4.9 | [TC-MODEL-1.gif](../evidence/gif/TC-MODEL-1.gif) |  |

## 5. ข้อสังเกตที่ไม่ใช่ข้อบกพร่อง

- O-1: ข้อความผิดพลาดจากเซิร์ฟเวอร์เป็นภาษาอังกฤษ ขณะที่หน้าเว็บเป็นภาษาไทย (EXPLORATION CH-1)
- F-1: รายการ `poison` ทำให้ upstream ที่ปกติแสดง `data-state="down"` จนกว่าจะมีคำตอบสำเร็จครั้งถัดไป ซึ่งเป็นไปตามนิยามในข้อกำหนด (EXPLORATION CH-5) · TC-SYS-4 ยืนยันว่าเมื่อหยุด container จริง แถวนั้นเป็น `down` และอีกแถวเป็น `up`
