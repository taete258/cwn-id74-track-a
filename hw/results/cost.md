# Cost Report · SiteGate (`hw-74a-6q9pct`)

<!-- DRAFT: ยอดรวมจะยืนยันจาก vast_billing.csv (export 1–24 ชม. หลังลบเครื่อง) · K12 ต้องต่างไม่เกิน 1% -->

| รายการ | ค่า |
|---|---|
| Instance ID | `67064159` (offer `66758361` · machine `153725` · verified · Argentina) |
| ป้ายเครื่อง (label) | `hw-74a-6q9pct` |
| รุ่น GPU | `2 × NVIDIA GeForce RTX 3090` (24,576 MiB/ใบ) · Xeon E5-2680 v4 · RAM 96 GB · disk 60 GB |
| Image | `pytorch/pytorch:2.8.0-cuda12.8-cudnn9-runtime` |
| ราคาต่อชั่วโมง | GPU `$0.4267/h` + disk `$0.0167/h` = **`$0.4433/h`** · download `$0.0027/GB` · upload `$0.0040/GB` |
| เวลาเริ่ม (UTC) | `2026-12-21T03:40:51Z` (`start_date` ใน `vast_instance_end.json`) |
| เวลาจบ (UTC) | `2026-12-21T05:19:3x Z` ลบเครื่อง · `instances_empty.txt` ยืนยันว่าไม่มีเครื่องแล้วที่ `05:19:43Z` |
| เครื่องที่เปิดไม่ขึ้น / ลบทิ้งระหว่างทาง | ไม่มี (เช่าเครื่องเดียว) |

## ค่าใช้จ่าย (จากหน้า Billing ของ Vast.ai · รอเทียบกับ `vast_billing.csv`)

| หมวด | รายละเอียดจาก Vast.ai | USD |
|---|---|---:|
| GPU | `1.67 hours at $0.43/hour` | `0.71` |
| Disk (storage) | `1.73 hours at $0.02/hour` | `0.03` |
| Download | `0.5 GB at $0.002/GB` | `< 0.01` |
| Upload | `0.2 GB at $0.01/GB` | `< 0.01` |
| **รวม** | แถว `Instance 67064159 · 1.00 days in period` | **`0.74`** |

## เวลาตาม phase (จาก `heartbeat.jsonl`, 483 บรรทัด)

| ช่วง | UTC | นาที |
|---|---|---:|
| boot + ติดตั้ง (ก่อนเปิด recorder) | 03:40:51 – 03:46:22 | 5.5 |
| `setup` | 03:46:22 – 03:58:53 | 12.5 |
| `train` | 03:58:53 – 04:12:51 | 14.0 |
| `eval` | 04:12:51 – 04:16:41 | 3.8 |
| `serve` | 04:16:41 – 04:24:11 | 7.5 |
| `load` | 04:24:11 – 04:51:24 | 27.2 |
| `failover` | 04:51:24 – 04:54:15 | 2.9 |
| `teardown` (ถึง heartbeat สุดท้าย) | 04:54:15 – 04:59:04 | 4.8 |
| รอคำยืนยันลบเครื่อง → ลบ | 04:59:04 – 05:19:3x | 20.5 |
