# คำตอบของ AI · ระยะ B · SiteGate

ผู้วางแผนและตรวจ: Claude Code (claude-opus-5-5) · ผู้สร้าง: Codex `cyolo1` + Antigravity `gyolo1` · 17 ธ.ค. 2569 · สรุปจากคำตอบจริง

- ทีมเสร็จ 13/13 บล็อก ใน 41.9 นาที (แผน 96.2) · run `sitegate-20261217-222927`
- B02: `gyolo1` สร้างภาพไม่ได้ (HTTP 503) ระบบย้ายให้ `cyolo1` ทำสำเร็จ
- B11: ผู้ตรวจ Codex ให้แก้ 2 รอบ อนุมัติรอบ 3
- B13: web 11 test · mock-ai 3 · eval 8 · loadgen 6 · serve 4 · train 9 ผ่านทั้งหมด (ตัวเลขจาก `app/TEST.md`)

## สิ่งที่ Claude Code แก้หลังทีมจบ

1. `X-Request-Id` และ `X-Upstream` มีค่าซ้ำสองชุด เพราะทั้ง AI server จำลองและ NGINX ใส่ → NGINX ซ่อนค่าจากข้างหลัง (4 ไฟล์ config)
2. `ai/serve/cluster.sh` อ่าน weights ที่ `results/train/` → แก้เป็น `results/train/weights/`
3. `ai/train/train.py` ใช้ checkpoint สุดท้ายแทน Baseline ถ้าไม่ได้บันทึก epoch 3 → แก้ให้หยุดพร้อมข้อความผิดพลาด
4. Next.js 15.5.9 → 15.5.31

## ผลทดสอบบน Docker Compose จริง

- V1–V16 ผ่านทุกจุดที่ทดสอบในโหมดปกติ (รอบแรกตก 1 จุดคือข้อ 1 ข้างบน แก้แล้วทดสอบซ้ำผ่าน)
- V17: เปิด `BUG_MODE=1` แล้วชุดทดสอบของเราตก 4 รายการ (ต้องการอย่างน้อย 3 กติกา)
- โค้ดเทรน/serving ยังไม่ได้รันบน GPU จริง
