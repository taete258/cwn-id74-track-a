# Prompts · SiteGate

พรอมต์ที่ใช้จริงทุกขั้น เรียงตามเวลา · คำตอบอยู่ใน `results/answers/`

## ระยะ A · 17 ธ.ค. 2569 · Claude Code (claude-opus-5-5)

ขั้น A1–A4 สั่งรวมครั้งเดียว โดยก่อนหน้านั้นให้ Claude Code อ่านโจทย์กลาง ไฟล์โจทย์ข้อ 7 และวางแผนแล้ว

> วางแผนเลยเราจะทำการบ้านกัน ของเราเลข id 74

> เริ่มระยะ A

คำตอบ: `results/answers/A.md`

## ระยะ B · 17 ธ.ค. 2569 · Claude Code วางแผน · ทีม Codex (cyolo1) + Antigravity (gyolo1) สร้าง

> เราจะใช้แค่ cyolo1 กับ ag1

> เป้าหมายคือได้หลักฐานที่ต้องส่งการบ้านครบ

- B1: Claude Code เขียน `plan/blocks.json` (13 บล็อก) · ช่อง `detail` ของแต่ละบล็อกคือพรอมต์ที่ทีมได้รับ
- B2: `dagplan.py plan sitegate --accounts cyolo1,gyolo1` · What-if: `--accounts cyolo1:3,gyolo1:82`
- B3: `dagplan.py export sitegate` → `dagplan.py run sitegate --detach`
  - รอบแรก `sitegate-20261217-222341` หยุดกลางทาง เพราะ template ของ dag-planner สั่งให้เขียนเฉพาะไฟล์หลักของบล็อก ไฟล์อื่นจึงขาด
  - แก้ template ให้เขียนครบทุกไฟล์ในรายการ แล้วเริ่มใหม่ทั้งหมดเป็น `sitegate-20261217-222927` ซึ่งเป็นรอบที่ส่ง
- ตรวจหลังทีมจบ: Claude Code เปิด Docker Compose แล้วทดสอบผ่านเบราว์เซอร์ตาม V1–V16 และแก้จุดที่พบ
- ซ้อมก่อนเช่า GPU (19 ธ.ค.) > ซ้อม cluster.sh --fake ไปก่อนเลย
  - Claude Code รัน `cluster.sh up c1|c2|c3 --fake` ในคอนเทนเนอร์ Ubuntu 24.04 แล้วแก้ 3 จุด: `wait_ready` ไม่ได้รับเลขพอร์ต (`local p=$1`) · สลับโหมดด้วย `nginx -s reload` ไม่เปลี่ยน config จึงคัดลอกไปที่ `~/hw/nginx.active.conf` ทุกครั้ง · ตรวจ NGINX ด้วย pid file แทน `pgrep` ที่จับ zombie
  - ผลซ้อม: c3 กระจาย 40/40 ระหว่าง GPU 0/1 · หยุด GPU 1 กลางโหลด 400/400 ตอบ 200 · `test_server.py` ผ่าน 4/4
- ซ้อมเทรนแบบ smoke (20 ธ.ค.) > ซ้อมต่อเลย
  - Claude Code รัน `prepare_data.py`, `train.py`, `finish_train.py` แบบ `--smoke` บน CPU แล้วแก้ `train.py`: Ultralytics เรียก `on_fit_epoch_end` ซ้ำตอน final eval ทำให้ `val-log.csv` มี epoch เกินจำนวนที่ตั้ง และ `best_epoch` ผิด · ตอนนี้บันทึกแต่ละ epoch ครั้งเดียวและไม่เกิน `--epochs`
- ซ้อม eval, loadgen, failover (20 ธ.ค.) > ซ้อมต่อไปแบบเดิมให้แน่ใจ
  - Claude Code ใช้ชุดภาพปลอมรูปแบบเดียวกับชุดลับ (82 ภาพ + `manifest.csv`) กับเซิร์ฟเวอร์ fake · ผ่านทุกขั้น ไม่ต้องแก้โค้ด
- ซ้อม dashboard, timelapse, GIF, selfcheck (20 ธ.ค.) > ซ้อมต่อ
  - Claude Code รัน `agent.py` + `server.py` + `capture.mjs` (ภาพ 1280×720 ราว 50–70 KB) · `make_video.sh` · `web_gif.mjs` · `selfcheck.py` แล้วเปลี่ยนเพดานขนาดไฟล์ทุกตัวเป็นหน่วยฐานสิบ (3,000,000 / 10,000,000 / 150,000 ไบต์) เพราะเดิมใช้ MiB และ GIF 20 วินาทีได้ 3.06 MB ซึ่งเกิน 3 MB ถ้านับแบบฐานสิบ

คำตอบ: `results/answers/B.md`
