# E2E · C1 (serve) · hw-74a-6q9pct

เว็บบนเครื่องเรา (`AI_MODE=gpu`, build `fa0b53f`) → SSH tunnel → NGINX แบบที่ 3 บน Vast instance `67064159` · ส่ง 10 รายการแรกของ `ORDER` (NONCE ข้อ A) เป็นชุดเดียว (ชุด #2) จากบัญชี `staff1` เวลา 2026-12-21 04:22 UTC · ชุดนี้คือชุดที่เห็นใน `evidence/gif/gpu-e2e.gif` (ส่ง → หน้าผลการตรวจ → `/telemetry`)

| ลำดับ ORDER | id | สถานะ | x_upstream | กลุ่ม GPU | request_id | พบใน nginx_access.log |
|---|---|---|---|---|---|---|
| 1 | `95bb8a77` | INVALID | `127.0.0.1:8201` | GPU 1 | `5150d786d430ddc844cdb5d4047446dd` | 1 ครั้ง · upstream ตรง |
| 2 | `4cb46f55` | OK | `127.0.0.1:8101` | GPU 0 | `d6bbd5d6e8bf4308ade70d0c52a066fe` | 1 ครั้ง · upstream ตรง |
| 3 | `2c752480` | ALERT | `127.0.0.1:8202` | GPU 1 | `100bbf8eb2be643ff85aee655ec5e32a` | 1 ครั้ง · upstream ตรง |
| 4 | `fe046639` | INVALID | `127.0.0.1:8102` | GPU 0 | `b0153161623a99cc23d2cc4239062bc1` | 1 ครั้ง · upstream ตรง |
| 5 | `41476a09` | ALERT | `127.0.0.1:8203` | GPU 1 | `ae4d9019563e4b3a391814cb75c09869` | 1 ครั้ง · upstream ตรง |
| 6 | `3c8c2e54` | ALERT | `127.0.0.1:8204` | GPU 1 | `8f5c7058ee0c01016a1cdec6732131ec` | 1 ครั้ง · upstream ตรง |
| 7 | `658abba7` | ALERT | `127.0.0.1:8104` | GPU 0 | `959a251677b5f85026a74212229badf5` | 1 ครั้ง · upstream ตรง |
| 8 | `7f513402` | ALERT | `127.0.0.1:8103` | GPU 0 | `814ae81cf2fab60410157ad039cac451` | 1 ครั้ง · upstream ตรง |
| 9 | `b9707c77` | ALERT | `127.0.0.1:8102` | GPU 0 | `5c90fd0899d26fabf3c7ab08c4957257` | 1 ครั้ง · upstream ตรง |
| 10 | `2e2af96d` | WARN | `127.0.0.1:8203` | GPU 1 | `b96f85f8a45500d1f7c659e77a0df272` | 1 ครั้ง · upstream ตรง |

สรุป: 10/10 รายการได้สถานะ · ทุก `request_id` พบใน `results/serving/nginx_access.log` 1 ครั้งและ `$upstream_addr` ตรงกับ `x_upstream` · GPU 0 (81xx) 5 รายการ · GPU 1 (82xx) 5 รายการ

หมายเหตุ: ก่อนหน้านี้ 3 นาที (04:19 UTC) ส่ง 10 รายการเดียวกันเป็นชุด #1 แต่ GIF รอบนั้นอัดเฉพาะหน้า `/telemetry` จึงอัดใหม่ทั้งลำดับเป็นชุด #2 · คำขอของชุด #1 อยู่ใน `nginx_access.log` เช่นกัน
