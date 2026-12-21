# REPORT · sitegate

**run:** `sitegate-20261217-222927` · `/workspace/.agent-team/sitegate-20261217-222927` · โจทย์: สร้าง SiteGate (Final Homework แทร็ก A ข้อ 7) ให้ครบ: เว็บ Next.js + PostgreSQL Outbox + Dispatcher + โหมดจำลอง และสคริปต์เทรน YOLO11s, serving 2 GPU, วัดคุณภาพ, ยิงโหลด, Failover, dashboard ที่ออกไฟล์หลักฐานตรงตามโจทย์

## ตารางบล็อก (แผน vs จริง)

| บล็อก | สกิล | บัญชีแผน | บัญชีจริง | นาทีแผน | นาทีจริง | tokens (ไม่รวม cache read) | ครั้ง | สถานะ | ไฟล์ผล |
|---|---|---|---|---|---|---|---|---|---|
| **B01** | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 7.50 | 5.33 | 36,989 | 1 | ok | ✅ docker-compose.yml |
| B02 | 🖼️ image | cyolo1(ทำ) | gyolo1(ทำ), cyolo1(ทำ) | 7.50 | 3.38 | 28,627 | 2 | ok | ✅ web/public/logo.png |
| **B03** | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 18.75 | 3.20 | 24,294 | 1 | ok | ✅ web/lib/db.ts |
| B04 | 🔍 review | cyolo1(ทำ), gyolo1(ตรวจ) | cyolo1(ทำ), gyolo1(ตรวจ) | 22.50 | 3.37 | 60,139 | 2 | ok | ✅ web/lib/rules.ts |
| B05 | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 7.50 | 1.62 | 21,860 | 1 | ok | ✅ nginx/nginx.conf |
| **B06** | 🔍 review | cyolo1(ทำ), gyolo1(ตรวจ) | cyolo1(ทำ), gyolo1(ตรวจ) | 22.50 | 11.55 | 181,135 | 2 | ok | ✅ web/lib/dispatcher.ts |
| **B07** | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 12.50 | 1.78 | 98,056 | 1 | ok | ✅ web/app/api/submit/route.ts |
| **B08** | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 12.50 | 3.98 | 145,830 | 1 | ok | ✅ web/app/results/page.tsx |
| B09 | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 12.50 | 2.58 | 87,261 | 1 | ok | ✅ ai/train/train.py |
| B10 | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 18.75 | 9.30 | 83,412 | 1 | ok | ✅ ai/serve/cluster.sh |
| B11 | 🔍 review | gyolo1(ทำ), cyolo1(ตรวจ) | gyolo1(ทำ), cyolo1(ตรวจ) | 36.25 | 21.48 | 1,027,698 | 6 | ok | ✅ ai/loadgen/loadgen.py |
| B12 | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 12.50 | 3.53 | 160,614 | 1 | ok | ✅ dashboard/server.py |
| **B13** | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 18.75 | 5.78 | 73,386 | 1 | ok | ✅ TEST.md |

- tokens รวมของบล็อก **2,029,301** = ผลรวมจาก ledger ของ run (21 การเรียก) **2,029,301** ✅ ตรงกัน
- การเรียกที่ไม่ใช่บล็อก (ตรวจความพร้อม ฯลฯ): 0 ครั้ง · 0 tokens (ไม่นับในตาราง)
- เวลารวม: แผน 96.2 นาที · จริง 41.9 นาที
- บล็อกเสร็จ 13/13

## ภาพ

![Gantt จริง](gantt-actual.png)

![แผน vs จริง](compare.png)

## ความต่างระหว่างแผนกับของจริง

- B02: แผน cyolo1(ทำ) → จริง gyolo1(ทำ), cyolo1(ทำ)
- (export ส่งเป็นฝั่ง yolo/cyolo ไม่ผูกบัญชี เพื่อให้ failover ของ agent-team ทำงาน → agent-team เลือกบัญชีในฝั่งเองตามโหลด/โควตา ดู references/run.md)
- event worker_switch: B02 gyolo1→cyolo1 gyolo1 สร้างภาพไม่ได้ (image_unavailable): IMAGE_FAILED: transport error (Unavailable, HTTP 503): No capacity available for model gemini-nano-…

## ตัวปรับเวลา k (calib.json)

`/workspace/plans/calib.json`: {"cyolo": 0.3542, "image": 0.4511, "review": 0.448, "gyolo": 0.2377}

k = นาทีจริง ÷ นาทีแผน (ก่อนคูณ k) แยกตามสกิล · `plan` ครั้งถัดไปคูณเวลาแต่ละบล็อกด้วย k ของสกิลนั้น

## จำนวนรอบเขียน–ตรวจ

| บล็อก review | ผู้เขียน | ผู้ตรวจ | รอบ | ผล |
|---|---|---|---|---|
| B04 | cyolo1 | gyolo1 | 1 | APPROVED |
| B06 | cyolo1 | gyolo1 | 1 | APPROVED |
| B11 | gyolo1 | cyolo1 | 3 | รอบ 1: timeout ไม่ครอบเวลารวมของคำขอ · K15 และ K7 ตรวจไม่ครบ → รอบ 2: closed-loop มีหน่วง 20 ms · K11 ไม่ตรวจเวลาหยุด GPU → รอบ 3: APPROVED |

บล็อกอื่นทำรอบเดียว ยกเว้น B02 ที่เรียก 2 ครั้งเพราะย้ายบัญชี (ช่อง "ครั้ง" ในตารางคือจำนวนการเรียก AI)

## บล็อกที่คลาดจากแผนมากที่สุด

- **B04 กติกา R1–R4 · G1–G12:** แผน 22.50 นาที จริง 3.37 นาที เร็วกว่าแผน 19.13 นาที ซึ่งต่างมากที่สุดในทุกบล็อก
- **สาเหตุ:** แผนแรกยังไม่มี `calib.json` จึงใช้ k = 1 และเผื่อเวลา review หลายรอบ แต่กติกามีตารางค่าขอบครบใน `DESIGN.md` และเป็นฟังก์ชันล้วน ผู้ตรวจจึงอนุมัติในรอบแรก
- **ทั้งแผนเร็วกว่าที่คาด** (96.2 → 41.9 นาที) ด้วยเหตุเดียวกัน · แผนครั้งถัดไปใช้ k ที่วัดได้: review 0.448 · cyolo 0.3542 · gyolo 0.2377
- **บล็อกที่ใช้ token มากที่สุด** คือ B11 (1,027,698) เพราะวน 3 รอบและผู้ตรวจอ่านไฟล์ทั้งชุดทุกรอบ
