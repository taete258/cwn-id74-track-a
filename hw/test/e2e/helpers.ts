import { test as base, expect, type Page, type APIRequestContext, type Response } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { execSync } from 'node:child_process';

export { expect };
export const APP_DIR = path.resolve(__dirname, '../../app');
const JPG = fs.readFileSync(path.join(__dirname, 'fixtures', 'base.jpg'));
const PNG = fs.readFileSync(path.join(__dirname, 'fixtures', 'base.png'));
const VIDEO_DIR = path.join(__dirname, 'videos');
const FINAL = new Set(['OK', 'WARN', 'ALERT', 'INVALID', 'ERROR']);

export type Row = { id: string; item: string; unit: string; urgent: string; status: string; original: string; seq: string; attempts: string; upstream: string; requestId: string };
export type FileSpec = { name: string; mimeType: string; buffer: Buffer };

/** Mock-pattern image; `size` pads the real JPG with zero bytes to an exact byte count. */
export function img(name: string, size?: number): FileSpec {
  const src = name.endsWith('.png') ? PNG : JPG;
  const buffer = size ? Buffer.concat([src, Buffer.alloc(size - src.length)]) : src;
  const mimeType = name.endsWith('.txt') ? 'text/plain' : name.endsWith('.png') ? 'image/png' : 'image/jpeg';
  return { name, mimeType, buffer };
}
export const many = (n: number, stem = 'p5_nh0_nm0_nv0', from = 1) =>
  Array.from({ length: n }, (_, i) => img(`${stem}_${String(from + i).padStart(3, '0')}.jpg`));
export const OK = 'p5_nh0_nm0_nv0', WARN = 'p5_nh0_nm1_nv0', ALERT = 'p5_nh1_nm0_nv0', INVALID = 'p0_nh0_nm0_nv0';

async function testApi(request: APIRequestContext, name: string, data?: object) {
  const r = await request.post(`/api/test/${name}`, { headers: { 'X-Test-Key': 'hw-test-key' }, data });
  expect(r.status(), `test API ${name}`).toBe(200);
  expect((await r.json()).ok, `test API ${name} ok`).toBe(true);
}
export const reset = (r: APIRequestContext) => testApi(r, 'reset');
export const pause = (r: APIRequestContext, paused: boolean) => testApi(r, 'dispatcher', { paused });

export async function login(page: Page, user: string, password = 'Hw-test-pass') {
  await page.context().clearCookies();
  await page.goto('/login');
  await page.getByTestId('login-username').fill(user);
  await page.getByTestId('login-password').fill(password);
  await page.getByTestId('login-submit').click();
  if (password === 'Hw-test-pass') await page.waitForURL((u) => !u.pathname.startsWith('/login'));
}

/** Submit through /submit; returns the POST /api/submit response, or null when the page sent none. */
export async function submit(page: Page, files: FileSpec[], urgent = false): Promise<Response | null> {
  await page.goto('/submit');
  if (urgent) await page.getByTestId('submit-urgent').check();
  if (files.length) await page.getByTestId('submit-files').setInputFiles(files);
  const resp = page
    .waitForResponse((r) => r.url().includes('/api/submit') && r.request().method() === 'POST', { timeout: 15_000 })
    .catch(() => null);
  await page.getByTestId('submit-send').click();
  const r = await resp;
  if (r?.ok()) await expect(page.getByTestId('submit-error')).toHaveCount(0);
  return r;
}
export const expectAccepted = (r: Response | null, msg = 'submit accepted') => expect(r?.ok() ? r.status() : r?.status() ?? 'no request', msg).toBe(201);

/** Submit in batches of <= 30 (G1), each must be accepted. */
export async function submitAll(page: Page, files: FileSpec[], urgent = false) {
  for (let i = 0; i < files.length; i += 30) {
    const r = await submit(page, files.slice(i, i + 30), urgent);
    expectAccepted(r, `batch ${i / 30 + 1}`);
  }
}

export async function readRows(page: Page): Promise<Row[]> {
  await page.goto('/results');
  return page.$$eval('[data-testid=result-row]', (els) =>
    els.map((e) => {
      const d = (e as HTMLElement).dataset;
      const src = e.querySelector('img')?.getAttribute('src') ?? '';
      return { id: src.split('/')[3] ?? '', item: d.item ?? '', unit: d.unit ?? '', urgent: d.urgent ?? '', status: d.status ?? '', original: d.originalStatus ?? '', seq: d.seq ?? '', attempts: d.attempts ?? '', upstream: d.upstream ?? '', requestId: d.requestId ?? '' };
    }),
  );
}
/** Reload /results until `n` rows all have a final status. */
export async function waitFinal(page: Page, n: number, timeoutMs = 90_000): Promise<Row[]> {
  const end = Date.now() + timeoutMs;
  let rows: Row[] = [];
  while (Date.now() < end) {
    rows = await readRows(page);
    if (rows.length === n && rows.every((r) => FINAL.has(r.status))) return rows;
    await page.waitForTimeout(1000);
  }
  throw new Error(`waitFinal: expected ${n} final rows, got ${rows.length} (${rows.filter((r) => !FINAL.has(r.status)).length} not final)`);
}
export const statusOf = (rows: Row[], item: string) => rows.find((r) => r.item === item)?.status;

export async function reportRow(page: Page, unit = 'U1') {
  await page.goto('/report');
  const row = page.locator(`[data-testid=report-row][data-unit=${unit}]`);
  await expect(row).toHaveCount(1);
  return row.evaluate((e) => ({ ...(e as HTMLElement).dataset }));
}

/** Override one row as the logged-in reviewer. */
export async function override(page: Page, item: string, status: string, reason: string) {
  await page.goto('/results');
  await page.locator(`[data-testid=result-row][data-item="${item}"]`).getByTestId('override-open').click();
  await page.getByTestId('override-status').selectOption(status);
  await page.getByTestId('override-reason').fill(reason);
  const resp = page.waitForResponse((r) => r.url().includes('/override')).catch(() => null);
  await page.getByTestId('override-submit').click();
  return resp;
}

export const compose = (args: string) =>
  execSync(`docker compose -p ${process.env.COMPOSE_PROJECT_NAME ?? 'sitegate'} ${args}`, { cwd: APP_DIR, stdio: 'pipe' }).toString();

/** Show a check result on the page so API-only steps are visible in the GIF. */
export async function show(page: Page, title: string, lines: string[]) {
  const esc = (s: string) => s.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]!);
  await page.setContent(`<body style="font:18px sans-serif;padding:24px"><h2>${esc(title)}</h2><pre style="font-size:16px;white-space:pre-wrap">${lines.map(esc).join('\n')}</pre></body>`);
  await page.waitForTimeout(1200);
}

/** Every test: fresh DB, then a closing result card, then the video saved as videos/<TC>.webm. */
export const test = base.extend<{ tc: string }>({
  tc: async ({ page, request }, use, info) => {
    const tc = info.title.split(' ')[0];
    await reset(request);
    await use(tc);
    await page.waitForTimeout(1500).catch(() => {}); // hold the last screen in the GIF
    const color = info.status === info.expectedStatus ? '#1a7f37' : '#cf222e';
    await show(page, `${tc} · ${info.status === info.expectedStatus ? 'PASS' : 'FAIL'}`, [info.title, ...(info.error?.message ? [info.error.message.slice(0, 600)] : [])]).catch(() => {});
    await page.evaluate((c) => (document.body.style.borderTop = `12px solid ${c}`), color).catch(() => {});
    await page.waitForTimeout(800);
    const video = page.video();
    await page.close();
    fs.mkdirSync(VIDEO_DIR, { recursive: true });
    await video?.saveAs(path.join(VIDEO_DIR, `${tc}.webm`));
  },
});
