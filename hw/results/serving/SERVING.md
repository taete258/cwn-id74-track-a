# Serving Benchmark & Failover · SiteGate (C5 · `hw-74a-6q9pct`)

- **Instance:** `67064159` · `2 × NVIDIA GeForce RTX 3090` (24,576 MiB/GPU) · CPU `Xeon E5-2680 v4` (28 effective vCPU) · Argentina
- **Model:** `best.pt` (YOLO11s fine-tune · `imgsz=640` · `conf_threshold=0.2`)
- **SLO (SiteGate):** `p95_ms ≤ 500` และ `error_rate < 1%` · ช่วงวัดตาม protocol (warm-up 10 s + วัด 60 s ต่อขั้น ไม่ย่อ)
- ตัวเลขทั้งหมดในไฟล์นี้มาจาก `summary.json` · `failover_timeline.json` · `loadgen_raw.jsonl` · `nginx_error.log` และ `evidence/live/heartbeat.jsonl` (branch `evidence-live`)

## 1. ค่าที่ตั้งจริง

| พารามิเตอร์ | `c1` | `c2` | `c3` |
|---|---|---|---|
| GPU | 1 (GPU 0) | 1 (GPU 0) | 2 (GPU 0 + GPU 1) |
| จำนวน process | 1 (`8101`) | 1 (`8101`) | 8 (GPU 0: `8101–8104` · GPU 1: `8201–8204`) · uvicorn `--workers 1` ต่อ process |
| โหมด (`MODE`) | `single` | `micro` | `micro` |
| `MAX_BATCH` | `1` | `32` | `32` |
| `MAX_WAIT_MS` | `5` | `5` | `5` |
| `max-num-seqs` | ไม่ใช้ (แทร็ก A ไม่มี vLLM) | ไม่ใช้ | ไม่ใช้ |
| NGINX balancing | `least_conn` | `least_conn` | `least_conn` |
| `max_fails` / `fail_timeout` | `1` / `10s` | `1` / `10s` | `1` / `10s` |
| `proxy_next_upstream` | `error timeout non_idempotent` | เหมือนกัน | เหมือนกัน |
| timeouts | connect `2s` · send/read `60s` | เหมือนกัน | เหมือนกัน |
| `worker_processes` | `auto` | `auto` | `auto` |
| ไฟล์ | `nginx_c1.conf` | `nginx_c2.conf` | `nginx.conf` |

ค่า API key อยู่ในไฟล์ `include /root/hw/ai_key.nginx.conf` บนเครื่องเช่า ไม่ได้ commit

## 2. ความจุและอัตราส่วน

| แบบ | ความจุ (N) | p95 ที่ความจุ | rps ที่ความจุ | Throughput สูงสุด (rps) | Error | เหตุที่หยุด |
|---|---:|---:|---:|---|---:|---|
| **`c1`** | **`16`** | `276 ms` | `64.18` | `64.18` (N=16, p95=`276 ms`) | `0.0%` ทุกขั้น | ไม่ผ่าน SLO 2 ขั้นติดกัน (N=32 p95=`562 ms`, N=48 p95=`906 ms`) |
| **`c2`** | **`32`** | `390 ms` | `137.23` | `137.23` (N=32, p95=`390 ms`) | `0.0%` ทุกขั้น | ไม่ผ่าน SLO 2 ขั้นติดกัน (N=48 p95=`1821 ms`, N=64 p95=`2876 ms`) |
| **`c3`** | **`16`** | `80 ms` | `287.12` | `287.12` (N=16, p95=`80 ms`) | `0.0%` ทุกขั้น | ไม่ผ่าน SLO 2 ขั้นติดกัน (N=32 p95=`692 ms`, N=48 p95=`1760 ms`) |

- **`c2 ÷ c1`** = `32 ÷ 16` = **`2.00×`** (throughput สูงสุด `2.14×`)
- **`c3 ÷ c2`** = `16 ÷ 32` = **`0.50×`** (throughput สูงสุด `2.09×`)

### ทุกขั้น (`p95_ms` / `throughput_rps` / ผล)

| N | `c1` | `c2` | `c3` |
|---:|---|---|---|
| 1 | `33` / `36.30` / PASS | `45` / `24.57` / PASS | `54` / `19.47` / PASS |
| 2 | `40` / `60.43` / PASS | `52` / `44.38` / PASS | `58` / `39.55` / PASS |
| 4 | `69` / `63.12` / PASS | `62` / `77.03` / PASS | `66` / `74.15` / PASS |
| 8 | `143` / `61.82` / PASS | `114` / `95.67` / PASS | `67` / `160.70` / PASS |
| 16 | `276` / `64.18` / PASS **(ความจุ)** | `204` / `97.33` / PASS | `80` / `287.12` / PASS **(ความจุ)** |
| 32 | `562` / `61.60` / FAIL | `390` / `137.23` / PASS **(ความจุ)** | `692` / `161.13` / FAIL |
| 48 | `906` / `60.50` / FAIL | `1821` / `86.58` / FAIL | `1760` / `110.10` / FAIL |
| 64 | — | `2876` / `66.33` / FAIL | — |

## 3. คอขวด

1. **`c1` · ประมวลผลทีละภาพ:** throughput ตันที่ `60–64 rps` ตั้งแต่ N=2 (`60.43`) ถึง N=48 (`60.50`) ขณะที่ p95 โตตาม N (`40 → 276 → 562 ms`) คือคิวยาวขึ้นแต่งานต่อวินาทีไม่เพิ่ม · heartbeat ช่วง `c1` GPU 0 util มัธยฐาน `21%` (สูงสุด `25%`) จึงไม่ใช่ GPU เต็ม แต่เป็นงานต่อภาพบน CPU (รับ HTTP · ถอด JPEG · pre/post-process) ใน process เดียว
2. **`c2` · micro-batch ช่วยได้ 2 เท่า:** throughput สูงสุด `137.23 rps` ที่ N=32 (p95 `390 ms`) แล้วตกเหลือ `86.58 rps` ที่ N=48 (p95 `1,821 ms`) · GPU 0 util มัธยฐาน `19%` สูงสุด `53%` · คอขวดยังเป็น process เดียวฝั่ง CPU ที่ต้องรวม batch และทำ pre/post-process
3. **`c3` · ได้ throughput สูงสุดแต่ความจุต่ำกว่า `c2`:** ที่ N=16 ได้ `287.12 rps` p95 `80 ms` (สูงกว่า `c2` ทุกขั้น) แต่ที่ N=32 throughput **ตกลง** เหลือ `161.13 rps` และ p95 กระโดดเป็น `692 ms` · GPU util มัธยฐานเพียง `38%` / `44%` (สูงสุด `89%` / `93%`) จึงยังไม่ใช่ GPU เต็ม
   - หลักฐานฝั่งเครื่อง: `nginx_error.log` มี `146,120` บรรทัด *"a client request body is buffered to a temporary file"* เท่ากับจำนวนคำขอทั้งหมด (body ภาพใหญ่กว่า `client_body_buffer_size` ค่าเริ่มต้น จึงเขียนลงดิสก์ทุกคำขอ) และมีคำเตือน *"4096 worker_connections exceed open file resource limit: 1024"*
   - สมมติฐาน (ยังไม่ได้วัดแยก): 8 process × PyTorch ที่ใช้ thread ตามจำนวน core + loadgen + NGINX แย่ง CPU 28 vCPU ตัวเดียวกัน เมื่อ N สูงจึงสลับบริบทมากจน throughput ลดลง
   - สิ่งที่ควรลองต่อ: `torch.set_num_threads(2–3)` ต่อ process · เพิ่ม `client_body_buffer_size` ให้พอกับภาพ (เช่น `2m`) · `ulimit -n` สูงขึ้น · ลด process เหลือ 2–3 ต่อ GPU

## 4. Failover (C4)

- ผู้ใช้จำลอง `N_f = 8` · `t0_utc` `2026-12-21T04:51:24.938Z` · `stop_utc` `2026-12-21T04:51:54.939Z` (วินาทีที่ `30.0`) · หยุด `127.0.0.1:8201, 127.0.0.1:8202, 127.0.0.1:8203, 127.0.0.1:8204` · `restart_utc` = `null` (ไม่เปิดกลับใน 90 วินาที)

| ช่วง | คำขอ | error | GPU (heartbeat) |
|---|---:|---:|---|
| `[0, 30)` | `4,719` | **`0`** | GPU 0 util มัธยฐาน `68%` · GPU 1 `65%` (`3,544 MB`) |
| `[30, 40)` | `1,558` | **`0`** | GPU 1 หน่วยความจำ `3,544 → 1 MB` util `0%` · `nginx_error.log` บันทึก `connect() failed` ครั้งแรก `04:51:55` (หลังหยุด 1 วินาที) |
| `[40, 90)` | `7,746` | **`0`** | GPU 0 รับคนเดียว util มัธยฐาน `79%` สูงสุด `88%` · GPU 1 `1 MB` |

- **ผล:** `pass = true` · error `0` ตลอด `14,023` คำขอ เพราะ `proxy_next_upstream error timeout non_idempotent` ส่งคำขอที่ต่อ GPU 1 ไม่ได้ไป GPU 0 ทันที · ในช่วง `[40, 90)` มี `20` คำขอ (status `200` ทั้งหมด) ที่ `x_upstream` มีหลายที่อยู่ คือ NGINX ลองพอร์ตของ GPU 1 ก่อน 1–4 ตัวแล้วได้คำตอบจาก GPU 0 เพราะ `fail_timeout=10s` หมดแล้ว NGINX ลอง GPU 1 ซ้ำ แต่ยังได้คำตอบจาก GPU 0 จึงไม่เป็น error · `nginx_error.log` มี `connect() failed` และ `upstream server temporarily disabled` อย่างละ `52` บรรทัด
- GIF: `evidence/gif/gpu-load.gif` (ช่วง `c3`) · `evidence/gif/gpu-failover.gif` (วินาทีที่ ~23–43)
