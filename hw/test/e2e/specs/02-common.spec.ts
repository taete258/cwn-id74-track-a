import {
  test, expect, expectAccepted, login, submit, submitAll, readRows, waitFinal, statusOf, reportRow, override,
  pause, compose, show, img, many, OK, WARN, ALERT, INVALID, type FileSpec, type Row,
} from '../helpers';
import fs from 'node:fs';
import type { Page } from '@playwright/test';

// TEST-PLAN 4.2 · common rules G1–G12 (data: docs/TEST-DATA.md section 3)
const MB5 = 5 * 1024 * 1024;

async function expectRejected(page: Page, files: FileSpec[], urgent = false, rowsBefore = 0) {
  const r = await submit(page, files, urgent);
  if (r) expect(r.ok(), `HTTP ${r.status()} must be a rejection`).toBe(false);
  await expect(page.getByTestId('submit-error')).toBeVisible();
  await expect(page.getByTestId('submit-error')).not.toBeEmpty();
  expect((await readRows(page)).length, 'no row saved from the rejected batch').toBe(rowsBefore);
  return r;
}
/** staff submits [stem, count] groups (unique names), waits until all are final. */
async function seed(page: Page, groups: [string, number][], user = 'staff1') {
  await login(page, user);
  const files = groups.flatMap(([stem, n]) => many(n, stem));
  await submitAll(page, files);
  return waitFinal(page, files.length);
}
const seqOrder = (rows: Row[]) =>
  [...rows].sort((a, b) => Number(a.seq) - Number(b.seq)).map((r) => (r.urgent === 'true' ? 'U' : 'N')).join('');

// ---------- G1 batch size ----------
test('TC-G1-1 empty batch → rejected, 0 rows', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  await expectRejected(page, []);
});
test('TC-G1-2 1 then 2 files → accepted, 3 rows', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, many(1, OK)));
  expectAccepted(await submit(page, many(2, OK, 2)));
  expect((await waitFinal(page, 3)).length).toBe(3);
});
test('TC-G1-3 29 then 30 files → accepted, 59 rows', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, many(29, OK)));
  expectAccepted(await submit(page, many(30, OK, 30)));
  expect((await waitFinal(page, 59)).length).toBe(59);
});
test('TC-G1-4 31 files → rejected, 0 rows', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  await expectRejected(page, many(31, OK));
});

// ---------- G2 item size / type ----------
for (const [tc, name, size] of [['TC-G2-1', 'p5_nh0_nm0_nv0_big.jpg', MB5 - 1], ['TC-G2-2', 'p5_nh0_nm0_nv0_max.jpg', MB5], ['TC-G2-5', 'p5_nh0_nm0_nv0_max.png', MB5]] as const) {
  test(`${tc} ${name} ${size} bytes → accepted`, async ({ page, tc: _ }) => {
    await login(page, 'staff1');
    expectAccepted(await submit(page, [img(name, size)]));
    const rows = await waitFinal(page, 1);
    expect(rows[0].item).toBe(name);
  });
}
for (const [tc, bad] of [['TC-G2-3', img('p5_nh0_nm0_nv0_over.jpg', MB5 + 1)], ['TC-G2-4', img('note.txt')], ['TC-G2-6', img('p5_nh0_nm0_nv0_over.png', MB5 + 1)]] as const) {
  test(`${tc} ${bad.name} (${bad.buffer.length} bytes) + 1 normal → whole batch rejected`, async ({ page, tc: _ }) => {
    await login(page, 'staff1');
    await expectRejected(page, [bad, img('p5_nh0_nm0_nv0_ok.jpg')]);
  });
}

// ---------- G3 urgent ----------
for (const [tc, n] of [['TC-G3-1', 4], ['TC-G3-2', 5]] as const) {
  test(`${tc} urgent ${n} → accepted, data-urgent=true`, async ({ page, tc: _ }) => {
    await login(page, 'staff1');
    expectAccepted(await submit(page, many(n, OK), true));
    const rows = await waitFinal(page, n);
    expect(rows.filter((r) => r.urgent === 'true').length).toBe(n);
  });
}
test('TC-G3-3 urgent 6 → rejected, 0 rows', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  await expectRejected(page, many(6, OK), true);
});

// ---------- G4 4:1 ----------
test('TC-G4-1 normal 10 + urgent 5+5 while paused → UUUUNUUUUNUUNNNNNNNN', async ({ page, request, tc: _ }) => {
  await pause(request, true);
  await login(page, 'staff1');
  expectAccepted(await submit(page, many(10, `${OK}_n`)));
  expectAccepted(await submit(page, many(5, `${OK}_u`, 1), true));
  expectAccepted(await submit(page, many(5, `${OK}_u`, 6), true));
  const queued = await readRows(page);
  expect(queued.every((r) => r.status === 'QUEUED' && r.seq === '')).toBe(true);
  await pause(request, false);
  const rows = await waitFinal(page, 20);
  const order = seqOrder(rows);
  expect(order).toBe('UUUUNUUUUNUUNNNNNNNN');
  expect([order[3], order[8]], '3 urgent in a row → next may be urgent (seq 4, 9)').toEqual(['U', 'U']);
  expect([order[4], order[9]], '4 urgent in a row → next must be normal (seq 5, 10)').toEqual(['N', 'N']);
  const byseq = [...rows].sort((a, b) => Number(a.seq) - Number(b.seq));
  const thirdNormal = byseq.filter((r) => r.urgent === 'false')[2];
  expect(Math.max(...rows.filter((r) => r.urgent === 'true').map((r) => Number(r.seq)))).toBeLessThan(Number(thirdNormal.seq));
  const urgentItems = byseq.filter((r) => r.urgent === 'true').map((r) => r.item);
  expect(urgentItems, 'urgent picked in received order').toEqual([...urgentItems].sort());
});
test('TC-G4-2 urgent 5+5 only while paused → seq 1-10 urgent in received order', async ({ page, request, tc: _ }) => {
  await pause(request, true);
  await login(page, 'staff1');
  expectAccepted(await submit(page, many(5, `${OK}_u`, 1), true));
  expectAccepted(await submit(page, many(5, `${OK}_u`, 6), true));
  await pause(request, false);
  const rows = await waitFinal(page, 10);
  const byseq = [...rows].sort((a, b) => Number(a.seq) - Number(b.seq));
  expect(byseq.map((r) => r.seq)).toEqual(['1', '2', '3', '4', '5', '6', '7', '8', '9', '10']);
  expect(seqOrder(rows)).toBe('UUUUUUUUUU');
  expect(byseq.map((r) => r.item)).toEqual(byseq.map((r) => r.item).sort());
});

// ---------- G5 retry ----------
test('TC-G5-1 case_fail2.jpg → OK after 3 attempts', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, [img('case_fail2.jpg')]));
  const [row] = await waitFinal(page, 1);
  expect([row.status, row.attempts]).toEqual(['OK', '3']);
});
test('TC-G5-2 case_poison.jpg + 2 normal → ERROR/3, others OK', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  expectAccepted(await submit(page, [img('case_poison.jpg'), ...many(2, OK)]));
  const rows = await waitFinal(page, 3);
  const poison = rows.find((r) => r.item === 'case_poison.jpg')!;
  expect([poison.status, poison.attempts]).toEqual(['ERROR', '3']);
  expect(rows.filter((r) => r.item !== 'case_poison.jpg').map((r) => r.status)).toEqual(['OK', 'OK']);
});

// ---------- G6 429 ceiling ----------
async function queue(page: Page, request: Parameters<typeof pause>[0], n: number) {
  await pause(request, true);
  await login(page, 'staff1');
  await submitAll(page, many(n, OK));
  expect((await readRows(page)).length).toBe(n);
}
test('TC-G6-1 paused, 199 normal queued → all accepted', async ({ page, request, tc: _ }) => {
  await queue(page, request, 199);
});
test('TC-G6-2 199 queued + 1 → accepted (200)', async ({ page, request, tc: _ }) => {
  await queue(page, request, 199);
  expectAccepted(await submit(page, many(1, OK, 500)));
  expect((await readRows(page)).length).toBe(200);
});
for (const [tc, n, retry] of [['TC-G6-3', 1, '60'], ['TC-G6-4', 9, '120']] as const) {
  test(`${tc} 200 queued + ${n} → 429 Retry-After ${retry}`, async ({ page, request, tc: _ }) => {
    await queue(page, request, 200);
    const r = await expectRejected(page, many(n, OK, 500), false, 200);
    expect(r?.status()).toBe(429);
    expect(r?.headers()['retry-after']).toBe(retry);
  });
}
test('TC-G6-5 200 queued + urgent 5 → accepted (urgent not counted)', async ({ page, request, tc: _ }) => {
  await queue(page, request, 200);
  expectAccepted(await submit(page, many(5, OK, 500), true));
  expect((await readRows(page)).length).toBe(205);
});

// ---------- G8 override ----------
const ITEM = `${OK}_001.jpg`;
async function seedForOverride(page: Page) {
  await seed(page, [[OK, 1]]);
  await login(page, 'reviewer1');
}
test('TC-G8-1 reason 9 chars → rejected, status unchanged', async ({ page, tc: _ }) => {
  await seedForOverride(page);
  await override(page, ITEM, 'ALERT', 'ตรวจแล้วผ');
  await expect(page.getByTestId('override-error')).toBeVisible();
  expect(statusOf(await readRows(page), ITEM)).toBe('OK');
});
test('TC-G8-2 reason 10 chars → accepted', async ({ page, tc: _ }) => {
  await seedForOverride(page);
  expect((await override(page, ITEM, 'ALERT', 'ตรวจแล้วผิ'))?.ok()).toBe(true);
  expect(statusOf(await readRows(page), ITEM)).toBe('ALERT');
});
test('TC-G8-3 reason 11 chars, then override again → original kept, 2 history rows', async ({ page, tc: _ }) => {
  await seedForOverride(page);
  expect((await override(page, ITEM, 'ALERT', 'ตรวจแล้วผิด'))?.ok()).toBe(true);
  let row = (await readRows(page)).find((r) => r.item === ITEM)!;
  expect([row.status, row.original]).toEqual(['ALERT', 'OK']);
  expect((await override(page, ITEM, 'WARN', 'แก้ซ้ำครั้งที่สอง'))?.ok()).toBe(true);
  row = (await readRows(page)).find((r) => r.item === ITEM)!;
  expect([row.status, row.original]).toEqual(['WARN', 'OK']);
  const hist = compose(`exec -T db psql -U sitegate -d sitegate -tAF '|' -c "select o.from_status,o.to_status,u.username,o.created_at is not null from overrides o join users u on u.id=o.user_id order by o.id"`).trim().split('\n');
  await show(page, 'overrides table', hist);
  expect(hist).toEqual(['OK|ALERT|reviewer1|t', 'ALERT|WARN|reviewer1|t']);
});
test('TC-G8-4 9 chars + 5 trailing spaces → rejected', async ({ page, tc: _ }) => {
  await seedForOverride(page);
  await override(page, ITEM, 'ALERT', 'ตรวจแล้วผ     ');
  await expect(page.getByTestId('override-error')).toBeVisible();
  expect(statusOf(await readRows(page), ITEM)).toBe('OK');
});
test('TC-G8-5 staff1 override API → 403, no override button', async ({ page, tc: _ }) => {
  const [row] = await seed(page, [[OK, 1]]);
  await expect(page.getByTestId('override-open')).toHaveCount(0);
  const r = await page.request.post(`/api/results/${row.id}/override`, { data: { status: 'ALERT', reason: 'ตรวจแล้วผิดพลาด' } });
  await show(page, 'staff1 POST /api/results/:id/override', [`HTTP ${r.status()}`]);
  expect(r.status()).toBe(403);
});

// ---------- G9 / G10 daily rate ----------
const RATE: [string, string, [string, number][], Record<string, string>][] = [
  ['TC-G9-1', 'INVALID 2 → NA', [[INVALID, 2]], { okRate: 'NA', alert: 'none', total: '2' }],
  ['TC-G9-2', 'OK 9 + WARN 1 + INVALID 3 → 90.0', [[OK, 9], [WARN, 1], [INVALID, 3]], { okRate: '90.0', alert: 'none', nInvalid: '3', total: '13' }],
  ['TC-G9-4', 'OK 1 + WARN 15 → 6.3', [[OK, 1], [WARN, 15]], { okRate: '6.3', alert: 'red' }],
  ['TC-G10-1', 'OK 62 + WARN 7 → 89.9 red', [[OK, 62], [WARN, 7]], { okRate: '89.9', alert: 'red' }],
  ['TC-G10-2', 'OK 9 + WARN 1 → 90.0 none', [[OK, 9], [WARN, 1]], { okRate: '90.0', alert: 'none' }],
  ['TC-G10-3', 'OK 64 + WARN 7 → 90.1 none', [[OK, 64], [WARN, 7]], { okRate: '90.1', alert: 'none' }],
];
for (const [tc, title, groups, want] of RATE) {
  test(`${tc} ${title}`, async ({ page, tc: _ }) => {
    await seed(page, groups);
    await login(page, 'reviewer1');
    const got = await reportRow(page, 'U1');
    expect(got).toMatchObject(want);
  });
}
test('TC-G9-3 OK 9 + WARN 1, override 1 OK → ALERT → 80.0 red', async ({ page, tc: _ }) => {
  await seed(page, [[OK, 9], [WARN, 1]]);
  await login(page, 'reviewer1');
  expect(await reportRow(page, 'U1')).toMatchObject({ okRate: '90.0', alert: 'none' });
  expect((await override(page, ITEM, 'ALERT', 'ตรวจแล้วพบคนไม่ใส่หมวก'))?.ok()).toBe(true);
  expect(await reportRow(page, 'U1')).toMatchObject({ okRate: '80.0', alert: 'red', nAlert: '1' });
});
test('TC-G9-5 staff1 OK 2 · staff2 WARN 1 → units not mixed', async ({ page, tc: _ }) => {
  await seed(page, [[OK, 2]], 'staff1');
  await seed(page, [[WARN, 1]], 'staff2');
  await login(page, 'reviewer1');
  expect(await reportRow(page, 'U1')).toMatchObject({ okRate: '100.0', total: '2' });
  expect(await reportRow(page, 'U2')).toMatchObject({ okRate: '0.0', total: '1' });
});

// ---------- G11 CSV ----------
test('TC-G11-1 CSV header and numbers match report-row', async ({ page, tc: _ }) => {
  await seed(page, [[OK, 2], [WARN, 1], [INVALID, 1]]);
  await login(page, 'reviewer1');
  const ui = await reportRow(page, 'U1');
  const date = await page.getByTestId('report-date').inputValue();
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByTestId('report-export-csv').click()]);
  const csv = fs.readFileSync((await dl.path())!, 'utf8').trim().split(/\r?\n/);
  await show(page, dl.suggestedFilename(), csv);
  expect(csv[0]).toBe('date,unit,total,ok,warn,alert,invalid,error,ok_rate');
  const u1 = csv.find((l) => l.split(',')[1] === 'U1')!.split(',');
  expect(u1).toEqual([date, 'U1', ui.total, ui.nOk, ui.nWarn, ui.nAlert, ui.nInvalid, ui.nError, ui.okRate]);
});

// ---------- G12 permissions ----------
test('TC-G12-1 staff2 does not see U1 items', async ({ page, tc: _ }) => {
  await seed(page, [[OK, 2]], 'staff1');
  await login(page, 'staff2');
  const rows = await readRows(page);
  expect(rows.filter((r) => r.unit === 'U1')).toHaveLength(0);
});
test('TC-G12-2 admin1 submit and override APIs → 403', async ({ page, tc: _ }) => {
  const [row] = await seed(page, [[OK, 1]]);
  await login(page, 'admin1');
  const s = await page.request.post('/api/submit', { multipart: { files: { name: 'p5_nh0_nm0_nv0.jpg', mimeType: 'image/jpeg', buffer: img('x.jpg').buffer } } });
  const o = await page.request.post(`/api/results/${row.id}/override`, { data: { status: 'ALERT', reason: 'ตรวจแล้วผิดพลาด' } });
  await show(page, 'admin1 API calls', [`POST /api/submit → ${s.status()}`, `POST /api/results/${row.id}/override → ${o.status()}`]);
  expect([s.status(), o.status()]).toEqual([403, 403]);
});
test('TC-G12-3 staff1 opens /telemetry → /login or 403', async ({ page, tc: _ }) => {
  await login(page, 'staff1');
  const r = await page.goto('/telemetry');
  expect(new URL(page.url()).pathname === '/login' || r?.status() === 403).toBe(true);
});
test('TC-G12-4 landing page per role', async ({ page, tc: _ }) => {
  const got: string[] = [];
  for (const u of ['staff1', 'staff2', 'reviewer1', 'admin1']) {
    await login(page, u);
    got.push(`${u}:${new URL(page.url()).pathname}`);
  }
  expect(got).toEqual(['staff1:/submit', 'staff2:/submit', 'reviewer1:/results', 'admin1:/telemetry']);
});
