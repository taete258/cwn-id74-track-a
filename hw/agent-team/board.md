# board.md · run sitegate-20261217-222927
กระดานความรู้กลาง: อ่านก่อนเริ่มงาน เพิ่มข้อค้นพบแบบต่อท้ายเท่านั้น (ระบุผู้เขียนและเวลา)

- [2026-12-17 22:30:01 · team.py] ย้ายงาน B02 จาก gyolo1 ไป cyolo1: gyolo1 สร้างภาพไม่ได้ (image_unavailable): IMAGE_FAILED: transport error (Unavailable, HTTP 503): No capacity available for model gemini-nano-…

- [2026-12-17 22:37:48 · B04#w1@cyolo1] `admission()` คืน `null` เมื่อรับงานได้ หรือค่า `Retry-After` เป็นวินาทีเมื่อเกินเพดาน; `pickUrgent()` คืน boolean.

- [2026-12-17 22:38:07 · B03@cyolo1] Schema เพิ่มตารางตาม ER และ index งานคิว `(urgent, id) WHERE status = 'QUEUED'` กับ `items(created_at)` พร้อม advisory lock ใน migration

- [2026-12-17 22:44:13 · B10@cyolo1] `train-config.json` เป็นแหล่งค่า `conf_threshold` เดียว; ทุกโหมดใช้ access log ไฟล์ร่วมกันโดยไม่ตัดไฟล์ตอน reload.

- [2026-12-17 22:48:18 · B06#w1@cyolo1] `web/tests/rules.test.ts` ของ B04 import `../lib/rules.ts` ทำให้ `npx tsc --noEmit` ติด TS5097; เพิ่ม `--allowImportingTsExtensions` แล้ว typecheck ผ่านครับ.

- [2026-12-17 22:50:55 · B11#w1@gyolo1] B11 สร้างสคริปต์วัดคุณภาพ ยิงโหลด Failover และตัวตรวจ K1/K2/K5/K6/K7/K8/K9/K10/K11/K15 ครบทั้ง 9 ไฟล์ใน `ai/eval/` และ `ai/loadgen/` โดย `loadgen`/`run_eval` ใช้ `asyncio` + `httpx` อ่าน `X-Request-Id` และ `X-Upstream` จาก header ตรง, `summarize` ใช้ nearest-rank และรอบแรก, และ `test_eval.py` (5/5) กับ `test_loadgen.py` (4/4) ผ่านครบ (ทดสอบกับ proxy จำลองใน temp dir).

- [2026-12-17 22:51:37 · B07@gyolo1] `web/lib/auth.ts` มี `getSessionUser()` และ `web/lib/queries.ts` มี `getResultsForUser()`, `getDailyReport()`, `getBangkokToday()`, `getStampInfo()` สำหรับหน้าเว็บ; `POST /api/submit` รับได้ทั้ง `files[]` และ `files`.

- [2026-12-17 22:53:51 · B11#r1@cyolo1] ผลตรวจ B11 พบช่องว่างใน K7/K15 ของ selfcheck และการบังคับ timeout รวม 60 วินาทีของ loadgen แม้ชุดทดสอบปัจจุบันผ่านทั้งหมด (eval 5/5, loadgen 4/4)

- [2026-12-17 22:55:36 · B08@gyolo1] B08 สร้างหน้าเว็บทั้งหมดและ `data-testid` ครบแล้ว (`tsc --noEmit --allowImportingTsExtensions` ผ่าน, `npm test` 7/7 ผ่าน) แต่ `npm run build` ในคอนเทนเนอร์นี้ติด `SIGBUS` (135) ที่ `next-swc.linux-x64-gnu.node` ขณะเรียก `swc.loadBindings()` จึงยังต้องตรวจ `next build` ในสภาพแวดล้อม Docker/host ที่รองรับ.

- [2026-12-17 22:58:20 · B11#w2@gyolo1] B11#r2 เพิ่ม `asyncio.timeout` คุม timeout รวมต่อคำขอใน `loadgen.py`/`run_eval.py` และตรวจ K7 (1:1/ซ้ำ) กับ K15 (20s±5s/ความสอดคล้องกับล็อก) ใน `selfcheck.py`; ทดสอบ `test_eval.py` (7/7) + `test_loadgen.py` (5/5) ผ่านครบ 12/12 รายการ

- [2026-12-17 23:00:54 · B11#r2@cyolo1] ตรวจพบว่า loadgen หน่วง 20 ms หลัง error เร็ว ซึ่งผิดกติกา think time = 0; selfcheck K11 ยังไม่ตรวจเวลาหยุดและการเปิด GPU 1 กลับตามช่วงเวลาที่กำหนด

- [2026-12-17 23:03:11 · B11#w3@gyolo1] B11#r3 แก้ไข `loadgen.py` ให้ think time = 0 วินาทีจริงเมื่อเกิด error เร็ว และเสริม `selfcheck.py` K11 ตรวจเวลาหยุด 30±2 วินาทีกับห้ามเปิด GPU 1 กลับก่อน 90 วินาที (ตรวจทั้ง `failover_timeline.json`, `heartbeat.jsonl`, `loadgen_raw.jsonl`, `nginx_access.log`); ชุดทดสอบ `test_eval.py` (8/8) + `test_loadgen.py` (6/6) ผ่านครบ 14/14 รายการ

- [2026-12-17 23:05:42 · B11#r3@cyolo1] ตรวจทาน B11.r3 ผ่าน; ยืนยันไฟล์ครบ 9 ไฟล์และชุดทดสอบทั้งหมดผ่าน 14/14 รายการ.

- [2026-12-17 23:11:30 · B13@cyolo1] `npm test` ครอบคลุมทั้ง rules และ dispatcher แล้ว; ลบ `web/node_modules` และ `web/.next` ก่อนจบ.
