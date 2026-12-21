# Test Plan · SiteGate (แทร็ก A ข้อ 7)

ป้ายเครื่อง `hw-74a-6q9pct` · ผู้เขียน: Claude Code (Anthropic · Claude Opus) บนเครื่องของเจ้าของงาน · ผู้ตรวจไขว้: ดู [PLAN-REVIEW.md](PLAN-REVIEW.md) · ข้อมูลทดสอบ: [docs/TEST-DATA.md](../docs/TEST-DATA.md) · Charter และผลสำรวจ: [CHARTERS.md](CHARTERS.md) · [EXPLORATION.md](EXPLORATION.md)

## 1. ขอบเขต

| อยู่ในขอบเขต | นอกขอบเขต (มีหลักฐานที่อื่น) |
|---|---|
| เว็บโหมดจำลองทุกหน้าและทุก API · กติกา R1–R4 · G1–G12 · Dispatcher · NGINX `least_conn` + Failover ของโหมดจำลอง · API ทดสอบ · ไฟล์ผลของโมเดล (`model-card.json` · `predictions.jsonl`) | ความเร็วและ Failover บน GPU จริง → [SERVING.md](../results/serving/SERVING.md) · คุณภาพบนชุดลับ → [COMPARE.md](../results/train/COMPARE.md) |

## 2. สภาพแวดล้อม

- `cd hw/app && cp .env.example .env && docker compose up -d --build` · `AI_MODE=mock` · `ENABLE_TEST_API=1` · `BUG_MODE=0` (ล่าบั๊กใช้ `BUG_MODE=1`) · `MOCK_DELAY_MS=200`
- Playwright `@playwright/test` · Chromium · 1 worker เรียงลำดับ (TC ใช้ฐานข้อมูลร่วมกัน) · `video: on` → แปลงเป็น `evidence/gif/TC-*.gif` (≤ 3 MB · ≤ 20 วินาที)
- ทุก TC เริ่มด้วย `POST /api/test/reset` และตรวจว่าตอบ `{"ok":true}` (บทเรียนจาก EXPLORATION CH-3 ข้อ 1)
- ภาพทดสอบสร้างในหน่วยความจำจาก JPG 64×64 1 ไฟล์ (`e2e/fixtures/base.jpg`) ตั้งชื่อตามรูปแบบจำลอง · ไฟล์ขนาดขอบเติมไบต์ศูนย์ท้ายไฟล์

## 3. ระดับความสำคัญ

- **P1** = กติกาที่ชุดตรวจของผู้สอนวัด (R1–R4 · G1–G8 · G12) และ FR ที่ทำให้ระบบใช้ไม่ได้
- **P2** = รายงาน · CSV · telemetry · การกรอง · ไฟล์ผลของโมเดล

## 4. Test Case

ข้อมูลของแต่ละข้ออยู่ใน [TEST-DATA.md](../docs/TEST-DATA.md) ตามรหัสเดียวกัน · "ส่ง" = `staff1` ส่งผ่านหน้า `/submit` แล้วรอจนทุกแถวได้สถานะสุดท้าย

### 4.1 กติกาเฉพาะข้อ R1–R4 · G7 · รูปแบบจำลอง (ขั้นต่ำของโจทย์หัวข้อ 9 = 18 ข้อแรก)

| TC | FR / BR | ขั้นตอน | ผลที่คาด | P |
|---|---|---|---|---|
| TC-R1-1 | FR-06 · R1 | ส่ง `p5_nh0_nm0_nv0.jpg` | `OK` | P1 |
| TC-R1-2 | FR-06 · R1 | ส่ง `p5_nh1_nm0_nv0.jpg` | `ALERT` | P1 |
| TC-R1-3 | FR-06 · R1 | ส่ง `p5_nh2_nm0_nv0.jpg` | `ALERT` | P1 |
| TC-R2-1 | FR-06 · R2 | ส่ง `p5_nh0_nm0_nv0.jpg` | `OK` | P1 |
| TC-R2-2 | FR-06 · R2 | ส่ง `p5_nh0_nm1_nv0.jpg` | `WARN` | P1 |
| TC-R2-3 | FR-06 · R2 | ส่ง `p5_nh0_nm2_nv0.jpg` | `ALERT` | P1 |
| TC-R2-4 | FR-06 · R2 | ส่ง `p5_nh0_nm3_nv0.jpg` | `ALERT` | P1 |
| TC-R3-1 | FR-06 · R3 | ส่ง `p4_nh0_nm0_nv1.jpg` | `WARN` | P1 |
| TC-R3-2 | FR-06 · R3 | ส่ง `p4_nh0_nm0_nv2.jpg` | `WARN` | P1 |
| TC-R3-3 | FR-06 · R3 | ส่ง `p4_nh0_nm0_nv3.jpg` | `ALERT` | P1 |
| TC-R4-1 | FR-06 · R4 | ส่ง `p0_nh0_nm0_nv0.jpg` | `INVALID` | P1 |
| TC-R4-2 | FR-06 · R4 | ส่ง `p1_nh0_nm0_nv0.jpg` | `OK` | P1 |
| TC-R4-3 | FR-06 · R4 | ส่ง `p2_nh0_nm0_nv0.jpg` | `OK` | P1 |
| TC-R4-4 | FR-06 · R4 | ส่ง `p15_nh0_nm0_nv0.jpg` | `OK` | P1 |
| TC-R4-5 | FR-06 · R4 | ส่ง `p16_nh0_nm0_nv0.jpg` | `INVALID` | P1 |
| TC-R4-6 | FR-06 · R4 | ส่ง `p17_nh0_nm0_nv0.jpg` | `INVALID` | P1 |
| TC-PRI-1 | FR-06 · G7 | ส่ง `p16_nh1_nm0_nv0.jpg` | `INVALID` | P1 |
| TC-MOCK-1 | FR-14 | ส่ง `gate.jpg` | `OK` | P1 |
| TC-PRI-2 | FR-06 · G7 | ส่ง `p5_nh0_nm1_nv3.jpg` | `ALERT` | P1 |
| TC-MOCK-2 | FR-14 | ส่ง `p6_nh0_nm1_nv3_a.jpg` | `WARN` | P1 |

### 4.2 กติกากลาง G1–G12

| TC | FR / BR | ขั้นตอน | ผลที่คาด | P |
|---|---|---|---|---|
| TC-G1-1 | FR-03 · G1 | กดส่งโดยไม่เลือกไฟล์ | `submit-error` มีข้อความ · 0 แถว | P1 |
| TC-G1-2 | FR-02 · G1 | ส่ง 1 ไฟล์ แล้วส่ง 2 ไฟล์ | รับ · 3 แถว | P1 |
| TC-G1-3 | FR-02 · G1 | ส่ง 29 แล้ว 30 ไฟล์ | รับ · 59 แถว | P1 |
| TC-G1-4 | FR-03 · G1 | ส่ง 31 ไฟล์ | `submit-error` · 0 แถว | P1 |
| TC-G2-1 | FR-02 · G2 | JPG 5,242,879 ไบต์ | รับ · 1 แถว | P1 |
| TC-G2-2 | FR-02 · G2 | JPG 5,242,880 ไบต์ | รับ · 1 แถว | P1 |
| TC-G2-3 | FR-03 · G2 | JPG 5,242,881 ไบต์ + ภาพปกติ 1 | `submit-error` · 0 แถว | P1 |
| TC-G2-4 | FR-03 · G2 | `note.txt` + ภาพปกติ 1 | `submit-error` · 0 แถว | P1 |
| TC-G2-5 | FR-02 · G2 | PNG 5,242,880 ไบต์ (PR-2) | รับ · 1 แถว | P1 |
| TC-G2-6 | FR-03 · G2 | PNG 5,242,881 ไบต์ + ภาพปกติ 1 (PR-2) | `submit-error` · 0 แถว | P1 |
| TC-G3-1 | FR-02 · G3 | ติ๊กด่วน 4 ไฟล์ | รับ · `data-urgent="true"` 4 แถว | P1 |
| TC-G3-2 | FR-02 · G3 | ติ๊กด่วน 5 ไฟล์ | รับ · `data-urgent="true"` 5 แถว | P1 |
| TC-G3-3 | FR-03 · G3 | ติ๊กด่วน 6 ไฟล์ | `submit-error` · 0 แถว | P1 |
| TC-G4-1 | FR-05 · G4 | หยุด → ปกติ 10 → ด่วน 5 + 5 → เปิด | `data-seq` เรียงเป็น `UUUUNUUUUNUUNNNNNNNN` · ด่วนติดกัน 3 แล้วรายการถัดไปยังเป็นด่วน (seq 4 และ 9 · PR-3) · ด่วนติดกัน 4 แล้วถัดไปเป็นปกติ (seq 5 และ 10) · ด่วนทุกตัว seq < ปกติตัวที่ 3 | P1 |
| TC-G4-2 | FR-05 · G4 | หยุด → ด่วน 5 + 5 (ไม่มีปกติ) → เปิด | `data-seq` 1–10 เป็นด่วนทั้งหมด เรียงตามเวลาที่รับ | P1 |
| TC-G5-1 | FR-05 · G5 | ส่ง `case_fail2.jpg` | `OK` · `data-attempts="3"` | P1 |
| TC-G5-2 | FR-05 · G5 | ส่ง `case_poison.jpg` + ภาพปกติ 2 | `poison` = `ERROR` `data-attempts="3"` · อีก 2 แถว `OK` | P1 |
| TC-G6-1 | FR-04 · G6 | หยุด → ส่งปกติ 30 × 6 + 19 = 199 | รับครบ 199 | P1 |
| TC-G6-2 | FR-04 · G6 | ต่อจาก 199 ส่งเพิ่ม 1 | รับ · รวม 200 | P1 |
| TC-G6-3 | FR-04 · G6 | ต่อจาก 200 ส่งเพิ่ม 1 | HTTP 429 · `Retry-After: 60` · `submit-error` · ยังคง 200 แถว | P1 |
| TC-G6-4 | FR-04 · G6 | ค้าง 200 → ส่งปกติ 9 | HTTP 429 · `Retry-After: 120` (⌈9 ÷ 8⌉ × 60) | P1 |
| TC-G6-5 | FR-04 · G6 | ค้าง 200 → ติ๊กด่วน 5 | รับ · 205 แถว | P1 |
| TC-G8-1 | FR-08 · G8 | `reviewer1` แก้ด้วยเหตุผล `ตรวจแล้วผ` (9) | `override-error` · สถานะไม่เปลี่ยน | P1 |
| TC-G8-2 | FR-08 · G8 | เหตุผล `ตรวจแล้วผิ` (10) | รับ · `data-status` ใหม่ | P1 |
| TC-G8-3 | FR-08 · G8 | เหตุผล `ตรวจแล้วผิด` (11) แล้วแก้ซ้ำอีกครั้ง | รับ · `data-original-status` = สถานะจากโมเดล · ตาราง `overrides` มี 2 แถวของรายการนี้ (สถานะก่อนแก้ · ผู้แก้ `reviewer1` · เวลา) ไม่ถูกเขียนทับ (PR-4) | P1 |
| TC-G8-4 | FR-08 · G8 | 9 ตัวอักษร + ช่องว่างท้าย 5 | `override-error` (ตัดช่องว่างก่อนนับ) | P1 |
| TC-G8-5 | FR-12 · G8 | `staff1` เรียก `POST /api/results/<id>/override` | 403 · ไม่เห็นปุ่ม `override-open` | P1 |
| TC-G9-1 | FR-09 · G9 | `INVALID` 2 รายการ | `data-ok-rate="NA"` · `data-alert="none"` · `data-total="2"` | P2 |
| TC-G9-2 | FR-09 · G9 | OK 9 + WARN 1 + INVALID 3 | อัตรา `90.0` เท่ากับไม่มี INVALID · `data-n-invalid="3"` | P2 |
| TC-G9-3 | FR-08 · FR-09 · G9 | OK 9 + WARN 1 แล้วแก้ OK 1 เป็น `ALERT` | อัตรา `80.0` · `red` | P2 |
| TC-G9-4 | FR-09 · G9 | OK 1 + WARN 15 | `6.3` (ปัดครึ่งขึ้นจาก 6.25) | P2 |
| TC-G9-5 | FR-09 · G9 · G12 | `staff1` ส่ง OK 2 · `staff2` ส่ง WARN 1 (PR-6) | `report-row` U1 = `100.0` total 2 · U2 = `0.0` total 1 · ไม่ปนกัน | P2 |
| TC-G10-1 | FR-09 · G10 | OK 62 + WARN 7 | `89.9` · `red` | P2 |
| TC-G10-2 | FR-09 · G10 | OK 9 + WARN 1 | `90.0` · `none` | P2 |
| TC-G10-3 | FR-09 · G10 | OK 64 + WARN 7 | `90.1` · `none` | P2 |
| TC-G11-1 | FR-10 · G11 | ส่ง OK 2 + WARN 1 + INVALID 1 แล้วกด `report-export-csv` | หัวตาราง `date,unit,total,ok,warn,alert,invalid,error,ok_rate` · ตัวเลขทุกช่องตรง `report-row` | P2 |
| TC-G12-1 | FR-12 · G12 | `staff1` ส่ง 2 รายการ → `staff2` เปิด `/results` | `staff2` ไม่เห็นแถว `data-unit="U1"` | P1 |
| TC-G12-2 | FR-12 · G12 | `admin1` เรียก `POST /api/submit` และ `POST /api/results/<id>/override` | 403 ทั้งสอง | P1 |
| TC-G12-3 | FR-12 · G12 | `staff1` เปิด `/telemetry` | กลับ `/login` หรือ 403 | P1 |
| TC-G12-4 | FR-01 · FR-12 | เข้าสู่ระบบทั้ง 4 บัญชี | `staff1` `staff2` → `/submit` · `reviewer1` → `/results` · `admin1` → `/telemetry` | P1 |

### 4.3 ระบบ · FR ที่เหลือ

| TC | FR / BR | ขั้นตอน | ผลที่คาด | P |
|---|---|---|---|---|
| TC-AUTH-1 | FR-01 · NFR-05 | `staff1` รหัสผ่าน `wrong` | อยู่ที่ `/login` · `login-error` มีข้อความ | P1 |
| TC-AUTH-2 | FR-01 | `staff1` เข้าสู่ระบบ → ออกจากระบบ → เปิด `/results` (PR-1) | กลับ `/login` | P1 |
| TC-SYS-1 | FR-05 · FR-11 · FR-15 | ส่ง 30 รายการ | สถานะสุดท้ายครบใน 60 วินาที · `upstream-row` 2 แถว `data-count` > 0 · `logs/nginx_access.log` มี upstream 2 ค่า | P1 |
| TC-SYS-2 | FR-15 · NFR-03 | `docker compose stop mock-ai-1` → รอ 10 วินาที → ส่ง 20 | ไม่มี `ERROR` ครบ 20 (เปิด `mock-ai-1` กลับหลังจบ) | P1 |
| TC-SYS-3 | FR-07 | ส่งรวม 300 รายการ (10 ชุด) | `/results` มี 300 แถวในหน้าเดียว รายการใหม่อยู่บน | P2 |
| TC-SYS-4 | FR-11 | หยุด `mock-ai-1` แล้วส่งงานต่อเนื่อง 35 วินาที | แถว upstream ของ `mock-ai-1` เป็น `data-state="down"` · อีกแถว `up` · `telemetry-pending` กลับเป็น 0 | P2 |
| TC-SYS-5 | FR-13 | `GET /api/health` และดูท้ายหน้า 4 หน้า | `{"status":"ok"}` · `build-stamp` มี `hw-74a-6q9pct` · `mock` · commit 7 ตัว · เวลา UTC | P1 |
| TC-SYS-6 | FR-14 | เรียก `POST /api/test/reset` ไม่มี `X-Test-Key` | ไม่ใช่ 200 (401/403) และข้อมูลไม่ถูกล้าง | P1 |
| TC-SYS-7 | FR-15 · NFR-05 | จาก container `web` เรียก NGINX `POST /v1/detect` ไม่มี key และ key ผิด (PR-5) | 401 ทั้งสอง · ไม่มีบรรทัดใหม่ใน `nginx_access.log` (บันทึกใน `nginx_rejected.log`) | P1 |
| TC-SYS-8 | NFR-06 | ส่ง 3 รายการ → `docker compose restart web db` (PR-10) | หลังเปิดกลับ `/results` ยังมี 3 แถว สถานะเดิม | P2 |
| TC-FLT-1 | FR-17 | ส่ง OK 1 · WARN 1 · ALERT 1 · INVALID 1 แล้วติ๊ก "เฉพาะที่ต้องจัดการ" | เหลือ 2 แถว · `ALERT` อยู่บน `WARN` | P2 |
| TC-MODEL-1 | FR-16 · NFR-02 · NFR-07 | อ่าน `results/train/model-card.json` และ `results/quality/predictions.jsonl` · `baseline_predictions.jsonl` | `best.pt` และ `baseline.pt` มี sha256 64 ตัวอักษร · ไฟล์ผลทั้งสองมี 82 รายการ และ `id` ชุดเดียวกัน | P2 |

รวม **72** Test Case (P1 = 58 · P2 = 14) · 6 ข้อหลังสุดที่มีวงเล็บ `PR-…` เพิ่มจากการตรวจไขว้

## 5. Traceability

| FR / BR | Test Case |
|---|---|
| FR-01 | TC-AUTH-1 · TC-AUTH-2 · TC-G12-4 |
| FR-02 | TC-G1-2 · TC-G1-3 · TC-G2-1 · TC-G2-2 · TC-G3-1 · TC-G3-2 · TC-G2-5 |
| FR-03 | TC-G1-1 · TC-G1-4 · TC-G2-3 · TC-G2-4 · TC-G2-6 · TC-G3-3 |
| FR-04 | TC-G6-1 … TC-G6-5 |
| FR-05 | TC-G4-1 · TC-G4-2 · TC-G5-1 · TC-G5-2 · TC-SYS-1 |
| FR-06 | TC-R1-1 … TC-R4-6 · TC-PRI-1 · TC-PRI-2 |
| FR-07 | TC-SYS-3 |
| FR-08 | TC-G8-1 … TC-G8-4 · TC-G9-3 |
| FR-09 | TC-G9-1 … TC-G9-5 · TC-G10-1 … TC-G10-3 |
| FR-10 | TC-G11-1 |
| FR-11 | TC-SYS-1 · TC-SYS-4 |
| FR-12 | TC-G8-5 · TC-G12-1 … TC-G12-4 |
| FR-13 | TC-SYS-5 |
| FR-14 | TC-MOCK-1 · TC-MOCK-2 · TC-SYS-6 |
| FR-15 | TC-SYS-1 · TC-SYS-2 · TC-SYS-7 (+ GPU: SERVING.md) |
| FR-16 | TC-MODEL-1 (+ COMPARE.md) |
| FR-17 | TC-FLT-1 |
| R1 | TC-R1-1 · TC-R1-2 · TC-R1-3 |
| R2 | TC-R2-1 … TC-R2-4 |
| R3 | TC-R3-1 · TC-R3-2 · TC-R3-3 |
| R4 | TC-R4-1 … TC-R4-6 |
| G1 | TC-G1-1 … TC-G1-4 |
| G2 | TC-G2-1 … TC-G2-6 |
| G3 | TC-G3-1 · TC-G3-2 · TC-G3-3 |
| G4 | TC-G4-1 · TC-G4-2 |
| G5 | TC-G5-1 · TC-G5-2 |
| G6 | TC-G6-1 … TC-G6-5 |
| G7 | TC-PRI-1 · TC-PRI-2 |
| G8 | TC-G8-1 … TC-G8-5 |
| G9 | TC-G9-1 … TC-G9-5 |
| G10 | TC-G10-1 · TC-G10-2 · TC-G10-3 |
| G11 | TC-G11-1 |
| G12 | TC-G12-1 … TC-G12-4 · TC-G9-5 |
| NFR-05 · NFR-06 | TC-AUTH-1 · TC-SYS-7 · TC-SYS-8 |

## 6. Entry และ Exit Criteria

**Entry:** `GET /api/health` ตอบ 200 ภายใน 600 วินาที · `POST /api/test/reset` ตอบ `{"ok":true}`

**Exit (ส่งมอบได้เมื่อครบทุกข้อ):**

| # | เงื่อนไข | เกณฑ์ |
|---|---|---|
| EC-1 | รัน Test Case ครบ | 72 จาก 72 (100%) |
| EC-2 | อัตราผ่านรวม | ≥ 95% และ P1 ผ่าน 100% |
| EC-3 | ข้อบกพร่องรุนแรงสูงที่ยังเปิด | 0 |
| EC-4 | ชุดทดสอบจับบั๊กของ `BUG_MODE=1` | ≥ 3 จาก 3 กติกา |
| EC-5 | GIF ของทุก TC | 72 ไฟล์ · ไฟล์ละ ≤ 3 MB และ ≤ 20 วินาที |

## 7. ความเสี่ยง

| ความเสี่ยง | ผล | การลด |
|---|---|---|
| TC ใช้ฐานข้อมูลร่วมกัน | ผลของข้อก่อนปนข้อหลัง | 1 worker · `reset` ทุกข้อ · ตรวจคำตอบ `reset` |
| รอผลด้วยเวลาคงที่ | ผ่านบ้างไม่ผ่านบ้าง | รอจนทุกแถวเป็นสถานะสุดท้าย (timeout 60 วินาที) |
| รายการ `poison` ทำให้ upstream ที่ปกติแสดง `down` (EXPLORATION F-1) | ผู้ดูแลอ่านผิด | TC-SYS-4 ใช้การหยุด container จริง ไม่ใช้ `poison` |
| TC-SYS-2/4 หยุด `mock-ai-1` | ข้อถัดไปมี upstream เดียว | `docker compose start mock-ai-1` ใน `finally` และรอ 5 วินาที |
| รายงานรายวันขึ้นกับวันที่ Asia/Bangkok | รันข้ามเที่ยงคืนแล้วตัวเลขแยกวัน | ไม่รันช่วง 23:55–00:05 เวลาไทย |
