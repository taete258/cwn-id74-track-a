import { test, expect, expectAccepted, login, submit, waitFinal, img } from '../helpers';

// TEST-PLAN 4.1 · R1–R4 · G7 · mock pattern (data: docs/TEST-DATA.md section 2)
const CASES: [string, string, string][] = [
  ['TC-R1-1', 'p5_nh0_nm0_nv0.jpg', 'OK'],
  ['TC-R1-2', 'p5_nh1_nm0_nv0.jpg', 'ALERT'],
  ['TC-R1-3', 'p5_nh2_nm0_nv0.jpg', 'ALERT'],
  ['TC-R2-1', 'p5_nh0_nm0_nv0.jpg', 'OK'],
  ['TC-R2-2', 'p5_nh0_nm1_nv0.jpg', 'WARN'],
  ['TC-R2-3', 'p5_nh0_nm2_nv0.jpg', 'ALERT'],
  ['TC-R2-4', 'p5_nh0_nm3_nv0.jpg', 'ALERT'],
  ['TC-R3-1', 'p4_nh0_nm0_nv1.jpg', 'WARN'],
  ['TC-R3-2', 'p4_nh0_nm0_nv2.jpg', 'WARN'],
  ['TC-R3-3', 'p4_nh0_nm0_nv3.jpg', 'ALERT'],
  ['TC-R4-1', 'p0_nh0_nm0_nv0.jpg', 'INVALID'],
  ['TC-R4-2', 'p1_nh0_nm0_nv0.jpg', 'OK'],
  ['TC-R4-3', 'p2_nh0_nm0_nv0.jpg', 'OK'],
  ['TC-R4-4', 'p15_nh0_nm0_nv0.jpg', 'OK'],
  ['TC-R4-5', 'p16_nh0_nm0_nv0.jpg', 'INVALID'],
  ['TC-R4-6', 'p17_nh0_nm0_nv0.jpg', 'INVALID'],
  ['TC-PRI-1', 'p16_nh1_nm0_nv0.jpg', 'INVALID'],
  ['TC-MOCK-1', 'gate.jpg', 'OK'],
  ['TC-PRI-2', 'p5_nh0_nm1_nv3.jpg', 'ALERT'],
  ['TC-MOCK-2', 'p6_nh0_nm1_nv3_a.jpg', 'WARN'],
];

for (const [tc, file, expected] of CASES) {
  test(`${tc} ${file} → ${expected}`, async ({ page, tc: _ }) => {
    await login(page, 'staff1');
    expectAccepted(await submit(page, [img(file)]));
    const rows = await waitFinal(page, 1);
    expect(rows[0].item).toBe(file);
    expect(rows[0].status).toBe(expected);
    await page.locator('[data-testid=result-row]').first().scrollIntoViewIfNeeded();
  });
}
