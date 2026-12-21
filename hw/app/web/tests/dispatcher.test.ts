import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

// Node's strip-types test runner needs explicit extensions for these TS modules.
// The application itself uses TypeScript's bundler resolution and extensionless imports.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith(".") && !/\.(?:[cm]?js|ts)$/.test(specifier)) {
      try {
        return nextResolve(`${specifier}.ts`, context);
      } catch {
        // Fall through to Node's normal resolution for non-TypeScript imports.
      }
    }
    return nextResolve(specifier, context);
  },
});

const dispatcherPath = "../lib/dispatcher" + ".ts";
const rulesPath = "../lib/rules" + ".ts";
const telemetryPath = "../lib/telemetry" + ".ts";
const { canStartAttempt, recoveryStatus } = await import(dispatcherPath);
const { pickUrgent } = await import(rulesPath);
const { aggregateByPort, applyUpstreamState, splitUpstreamHeader } = await import(telemetryPath);

test("dispatcher takes no more than four urgent items while normal work waits", () => {
  let streak = 0;
  const choices: boolean[] = [];
  for (let index = 0; index < 6; index += 1) {
    const urgent = pickUrgent(true, true, streak);
    choices.push(urgent);
    streak = urgent ? streak + 1 : 0;
  }
  assert.deepEqual(choices, [true, true, true, true, false, true]);
});

test("attempt reservation stops at three and crash recovery preserves the retry budget", () => {
  assert.equal(canStartAttempt(0), true);
  assert.equal(canStartAttempt(2), true);
  assert.equal(canStartAttempt(3), false);
  assert.equal(recoveryStatus(0), "QUEUED");
  assert.equal(recoveryStatus(2), "QUEUED");
  assert.equal(recoveryStatus(3), "ERROR");
});

test("mock telemetry parses every upstream hop in the received header", () => {
  assert.deepEqual(splitUpstreamHeader(" 10.0.0.1:8101, 10.0.0.2:8201 "), ["10.0.0.1:8101", "10.0.0.2:8201"]);
  assert.deepEqual(splitUpstreamHeader(null), []);
});

test("GPU telemetry aggregates same-port entries and marks stale or failed upstreams down", () => {
  const now = Date.parse("2026-12-17T00:00:00.000Z");
  const rows = aggregateByPort([
    { upstream: "10.0.0.1:8101", count: 2, last_ok_at: "2026-12-17T00:00:00.000Z", last_fail_at: null },
    { upstream: "10.0.0.2:8101", count: 3, last_ok_at: "2026-12-17T00:00:00.000Z", last_fail_at: null },
    { upstream: "10.0.0.3:8201", count: 1, last_ok_at: "2026-12-17T00:00:00.000Z", last_fail_at: "2026-12-17T00:00:00.000Z" },
  ]);
  assert.equal(rows.length, 2);
  assert.equal(rows.find((row: { upstream: string; count: number }) => row.upstream.endsWith(":8101"))?.count, 5);
  const states = applyUpstreamState([
    { upstream: "gpu0:8101", count: 4, last_ok_at: "2026-12-17T00:00:00.000Z", last_fail_at: null },
    { upstream: "gpu1:8201", count: 1, last_ok_at: "2026-12-16T23:58:00.000Z", last_fail_at: "2026-12-17T00:00:00.000Z" },
  ], now);
  assert.equal(states.find((row: { upstream: string; state: string }) => row.upstream === "gpu0:8101")?.state, "up");
  assert.equal(states.find((row: { upstream: string; state: string }) => row.upstream === "gpu1:8201")?.state, "down");
});
