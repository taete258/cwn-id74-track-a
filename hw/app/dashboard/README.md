# SiteGate · Live Training Dashboard & Evidence Capturers

ป้ายเครื่อง: `hw-74a-6q9pct`

## ไฟล์ในโฟลเดอร์นี้

| ไฟล์ | รันที่ | หน้าที่ |
|---|---|---|
| `agent.py` | เครื่องที่เช่า (GPU) | HTTP JSON (stdlib) คืน `nvidia-smi`, ท้าย `train-log.csv`/`val-log.csv`, ความคืบหน้า/error/upstream ของไฟล์ predictions, `PHASE`, และ sha ของ `~/evidence` |
| `server.py` | เครื่องเรา | HTTP server (stdlib) เสิร์ฟ `index.html`, ดึงข้อมูลจาก `agent.py` ผ่าน SSH tunnel, และเสิร์ฟภาพ Vast.ai ล่าสุด |
| `index.html` | เครื่องเรา (เบราว์เซอร์) | หน้า Live Training Dashboard ขนาด `1280×720` แบบ offline (ไม่โหลดจากอินเทอร์เน็ต) มี 4 ช่อง + มุมจอ UTC/nonce/sha/phase |
| `vast_shot.mjs` | เครื่องเรา | จับภาพ `https://cloud.vast.ai/instances/` ด้วย Playwright โดยใช้ `VAST_STORAGE_STATE` นอก repository และเบลออีเมล/ยอดเงิน/API key ก่อนบันทึก (ไม่พบจุดเบลอ → ไม่บันทึกและแจ้ง error) |
| `capture.mjs` | เครื่องเรา | จับภาพหน้า dashboard ทุก 20 วินาทีแบบไม่สะสมความคลาดเคลื่อน (JPEG quality 70, กว้าง 1280, ≤ 150 KB) เฉพาะช่วง `train` และ `eval` แล้ว `scp` ขึ้นเครื่องที่เช่าผ่านไฟล์ชั่วคราว + `mv` |
| `backcheck.mjs` | เครื่องเรา | อัดวิดีโอ `vast_backcheck.mp4` (≤ 60s, 1280×720) หน้า Billing → Instances พร้อมเบลอข้อมูลส่วนตัวและซ้อนนาฬิกา UTC + nonce |
| `web_gif.mjs` | เครื่องเรา | อัดหน้าเว็บเป็น GIF (10 fps, กว้าง 960 px, ≤ 20 วินาที, ≤ 3 MB) |
| `make_video.sh` | เครื่องที่เช่า | รวมภาพ `frames/train_%04d.jpg` และ `frames/eval_%04d.jpg` เป็น `train.mp4` / `eval.mp4` (1 fps, ≤ 10 MB) |

## วิธีใช้งาน

### 1. เตรียม Playwright (เครื่องเรา)

```bash
cd dashboard
npm install
npx playwright install chromium
```

> **สำคัญ:** สร้าง storage state ของ Vast.ai ไว้นอก repository เท่านั้น เช่น `~/.secrets/vast_state.json` และห้าม commit หรือคัดลอกขึ้นเครื่องที่เช่า

### 2. เปิดตัวส่งข้อมูลบนเครื่องที่เช่า

```bash
export STUDENT_TAG=hw-74a-6q9pct
export NONCE=<your-12-char-nonce>
python3 agent.py --port 8095 --results-dir ~/hw/results --phase-file ~/hw/PHASE --evidence-dir ~/evidence
```

### 3. เปิด SSH tunnel + Dashboard (เครื่องเรา)

```bash
ssh -N -L 8095:127.0.0.1:8095 -p <SSH_PORT> root@<VAST_HOST> &
export STUDENT_TAG=hw-74a-6q9pct
export NONCE=<your-12-char-nonce>
export VAST_STORAGE_STATE=~/.secrets/vast_state.json
python3 server.py --port 8099 --agent-url http://127.0.0.1:8095
```

### 4. จับภาพ Vast.ai และ Timelapse (เครื่องเรา)

```bash
# จับภาพหน้า Vast.ai Instances ทุก 20 วินาที (เบลอก่อนบันทึกทุกครั้ง)
node vast_shot.mjs --interval 20 --out ./vast_latest.jpg &

# จับภาพ Dashboard ทุก 20 วินาที และส่งขึ้นเครื่องที่เช่าทันที
SCP_TARGET=root@<VAST_HOST> SSH_PORT=<SSH_PORT> node capture.mjs --wait
```

### 5. รวมวิดีโอ Timelapse (เครื่องที่เช่า)

```bash
./make_video.sh all ~/evidence/evidence/live/timelapse
```

### 6. อัดวิดีโอย้อนตรวจหลังลบเครื่อง (เครื่องเรา)

```bash
VAST_STORAGE_STATE=~/.secrets/vast_state.json NONCE=<your-12-char-nonce> \
  node backcheck.mjs --out vast_backcheck.mp4
```
