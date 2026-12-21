import assert from "node:assert/strict";
import test from "node:test";
import {
  admission,
  canAccess,
  CSV_COLUMNS,
  evaluateStatus,
  formatRate,
  isRed,
  MAX_ATTEMPTS,
  okRateTenths,
  pickUrgent,
  validateBatch,
  validateImage,
  validateReason,
} from "../lib/rules.ts";

test("R1–R4 apply precedence and exact boundaries", () => {
  assert.equal(evaluateStatus({ P: 1, NH: 0, NM: 0, NV: 0 }), "OK");
  assert.equal(evaluateStatus({ P: 1, NH: 1, NM: 0, NV: 0 }), "ALERT");
  assert.equal(evaluateStatus({ P: 1, NH: 0, NM: 1, NV: 0 }), "WARN");
  assert.equal(evaluateStatus({ P: 1, NH: 0, NM: 2, NV: 0 }), "ALERT");
  assert.equal(evaluateStatus({ P: 4, NH: 0, NM: 0, NV: 2 }), "WARN");
  assert.equal(evaluateStatus({ P: 4, NH: 0, NM: 0, NV: 3 }), "ALERT");
  assert.equal(evaluateStatus({ P: 0, NH: 0, NM: 0, NV: 0 }), "INVALID");
  assert.equal(evaluateStatus({ P: 16, NH: 0, NM: 0, NV: 0 }), "INVALID");
  assert.equal(evaluateStatus({ P: 17, NH: 1, NM: 1, NV: 1 }), "INVALID");
});

test("batch and image validation enforce size and format limits", () => {
  assert.equal(validateBatch(0, false), false);
  assert.equal(validateBatch(1, false), true);
  assert.equal(validateBatch(30, false), true);
  assert.equal(validateBatch(31, false), false);
  assert.equal(validateBatch(5, true), true);
  assert.equal(validateBatch(6, true), false);
  assert.equal(validateImage({ name: "a.JPG", mime: "image/jpeg", size: 5_242_879 }), true);
  assert.equal(validateImage({ name: "a.png", mime: "image/png", size: 5_242_880 }), true);
  assert.equal(validateImage({ name: "a.png", mime: "image/png", size: 5_242_881 }), false);
  assert.equal(validateImage({ name: "a.gif", mime: "image/gif", size: 100 }), false);
});

test("admission returns the specified retry delay and urgent jobs bypass the cap", () => {
  assert.equal(admission(199, 1, false), null);
  assert.equal(admission(200, 1, false), 60);
  assert.equal(admission(208, 1, false), 120);
  assert.equal(admission(500, 1, true), null);
});

test("dispatcher favors at most four urgent jobs while normal work waits", () => {
  assert.equal(pickUrgent(true, true, 3), true);
  assert.equal(pickUrgent(true, true, 4), false);
  assert.equal(pickUrgent(true, false, 8), true);
  assert.equal(pickUrgent(false, true, 0), false);
});

test("reason length counts trimmed Unicode code points", () => {
  assert.equal(validateReason("  123456789  "), false);
  assert.equal(validateReason("  1234567890  "), true);
  assert.equal(validateReason("😀😀😀😀😀😀😀😀😀😀"), true);
});

test("daily rate uses integer tenths and rounds half up", () => {
  assert.equal(okRateTenths(156, 2_344, 0), 62); // 6.24% -> 6.2%
  assert.equal(okRateTenths(1, 15, 0), 63);
  assert.equal(okRateTenths(313, 4_687, 0), 63); // 6.26% -> 6.3%
  assert.equal(formatRate(okRateTenths(1, 15, 0)), "6.3");
  assert.equal(okRateTenths(0, 0, 0), null);
  assert.equal(formatRate(null), "NA");
  assert.equal(isRed(899), true);
  assert.equal(isRed(900), false);
  assert.equal(isRed(901), false);
});

test("CSV fields and route permissions match the business rules", () => {
  assert.deepEqual(CSV_COLUMNS, ["date", "unit", "total", "ok", "warn", "alert", "invalid", "error", "ok_rate"]);
  assert.equal(canAccess("staff", "/submit"), true);
  assert.equal(canAccess("staff", "/report"), false);
  assert.equal(canAccess("reviewer", "/report"), true);
  assert.equal(canAccess("admin", "/telemetry"), true);
  assert.equal(canAccess("admin", "/results"), false);
  assert.equal(MAX_ATTEMPTS, 3);
});
