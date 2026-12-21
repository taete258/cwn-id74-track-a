#!/usr/bin/env node
/**
 * Drift-free 20-second timelapse capturer for SiteGate Live Training Dashboard.
 *
 * - Captures 1280x720 JPEG (quality 70, <= 150 KB)
 * - Captures ONLY when PHASE is 'train' or 'eval', and stops when PHASE changes
 * - Sequential filenames: train_0001.jpg, ... / eval_0001.jpg, ...
 * - Drift-free monotonic scheduling (20s default)
 * - Immediately uploads via scp to a temp file then atomic `mv` on the rented host, with retries
 */

import { execFile } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { promisify } from 'node:util';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

const execFileAsync = promisify(execFile);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const MAX_FRAME_BYTES = 150_000; // 150 KB

export function nextFrameNumber(framesDir, phase) {
  if (!fs.existsSync(framesDir)) return 1;
  const re = new RegExp(`^${phase}_(\\d{4})\\.jpg$`);
  let maxNum = 0;
  for (const name of fs.readdirSync(framesDir)) {
    const m = name.match(re);
    if (m) {
      const n = Number.parseInt(m[1], 10);
      if (n > maxNum) maxNum = n;
    }
  }
  return maxNum + 1;
}

export function formatFrameName(phase, num) {
  return `${phase}_${String(num).padStart(4, '0')}.jpg`;
}

async function fetchPhase(dashboardUrl) {
  const url = `${dashboardUrl.replace(/\/$/, '')}/api/data`;
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) {
    throw new Error(`Dashboard /api/data returned HTTP ${res.status}`);
  }
  const data = await res.json();
  return data?.agent?.phase ?? null;
}

async function captureUnderLimit(page, outPath, baseQuality = 70) {
  const qualities = [baseQuality, 60, 50, 40];
  for (const q of qualities) {
    const buf = await page.screenshot({ type: 'jpeg', quality: q, fullPage: false });
    if (buf.length <= MAX_FRAME_BYTES || q === qualities[qualities.length - 1]) {
      const tmp = `${outPath}.tmp.${process.pid}`;
      fs.writeFileSync(tmp, buf);
      fs.renameSync(tmp, outPath);
      return { bytes: buf.length, quality: q, withinLimit: buf.length <= MAX_FRAME_BYTES };
    }
  }
}

export async function uploadWithRetry(localPath, filename, {
  scpTarget,
  sshPort = '22',
  remoteDir = '~/evidence/evidence/live/timelapse/frames',
  retries = 3,
} = {}) {
  if (!scpTarget) return { uploaded: false, skipped: true };

  const remoteTmp = `${remoteDir.replace(/\/$/, '')}/.tmp_${filename}`;
  const remoteFinal = `${remoteDir.replace(/\/$/, '')}/${filename}`;
  const scpArgs = ['-P', String(sshPort), '-o', 'StrictHostKeyChecking=accept-new', localPath, `${scpTarget}:${remoteTmp}`];
  const sshArgs = ['-p', String(sshPort), '-o', 'StrictHostKeyChecking=accept-new', scpTarget, `mkdir -p ${remoteDir} && mv -f ${remoteTmp} ${remoteFinal}`];
  // scp to .tmp_ fails if the folder does not exist yet (first frame), so create it before uploading
  const mkdirArgs = ['-p', String(sshPort), '-o', 'StrictHostKeyChecking=accept-new', scpTarget, `mkdir -p ${remoteDir}`];

  let lastErr = null;
  for (let attempt = 1; attempt <= retries; attempt += 1) {
    try {
      if (attempt === 1) await execFileAsync('ssh', mkdirArgs, { timeout: 15000 });
      await execFileAsync('scp', scpArgs, { timeout: 25000 });
      await execFileAsync('ssh', sshArgs, { timeout: 15000 });
      return { uploaded: true, attempt };
    } catch (err) {
      lastErr = err;
      if (attempt < retries) {
        await new Promise((r) => setTimeout(r, 1500 * attempt));
      }
    }
  }
  throw new Error(`scp/mv failed after ${retries} attempts: ${lastErr?.message || lastErr}`);
}

export async function runCaptureLoop({
  dashboardUrl = process.env.DASHBOARD_URL || 'http://127.0.0.1:8099',
  framesDir = process.env.FRAMES_DIR || path.join(HERE, 'frames'),
  intervalSec = Number(process.env.CAPTURE_INTERVAL_SEC || 20),
  scpTarget = process.env.SCP_TARGET || '',
  sshPort = process.env.SSH_PORT || '22',
  remoteDir = process.env.REMOTE_FRAMES_DIR || '~/evidence/evidence/live/timelapse/frames',
  maxFrames = 0,
  waitForPhase = false,
  phaseOverride = null,
} = {}) {
  const resolvedFramesDir = path.resolve(framesDir);
  fs.mkdirSync(resolvedFramesDir, { recursive: true });

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 } });
  const page = await context.newPage();

  let activePhase = null;
  let frameNum = 1;
  let capturedCount = 0;

  try {
    await page.goto(dashboardUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(1000);

    const intervalNs = BigInt(Math.round(intervalSec * 1000)) * 1_000_000n;
    const t0 = process.hrtime.bigint();
    let tick = 0;

    while (true) {
      // a null phase is a transient agent read miss, not a phase change: keep the active phase
      const phase = phaseOverride || (await fetchPhase(dashboardUrl)) || activePhase;

      if (phase !== 'train' && phase !== 'eval') {
        if (activePhase !== null) {
          console.log(`[capture] PHASE changed from '${activePhase}' to '${phase}'; stopping.`);
          break;
        }
        if (!waitForPhase) {
          console.log(`[capture] PHASE is '${phase}' (expected train or eval); stopping.`);
          break;
        }
        console.log(`[capture] waiting for PHASE=train or eval (current='${phase}')...`);
      } else {
        if (activePhase !== null && phase !== activePhase) {
          console.log(`[capture] PHASE changed from '${activePhase}' to '${phase}'; stopping.`);
          break;
        }
        if (activePhase === null) {
          activePhase = phase;
          frameNum = nextFrameNumber(resolvedFramesDir, activePhase);
          console.log(`[capture] started phase='${activePhase}' at frame #${frameNum}`);
        }

        const filename = formatFrameName(activePhase, frameNum);
        const outPath = path.join(resolvedFramesDir, filename);
        const shot = await captureUnderLimit(page, outPath, 70);
        console.log(
          `[capture] ${filename} (${(shot.bytes / 1024).toFixed(1)} KB, q=${shot.quality}, ok=${shot.withinLimit})`
        );

        if (scpTarget) {
          try {
            const up = await uploadWithRetry(outPath, filename, { scpTarget, sshPort, remoteDir });
            console.log(`[capture] uploaded ${filename} (attempt ${up.attempt})`);
          } catch (err) {
            console.error(`[capture] UPLOAD ERROR for ${filename}: ${err.message}`);
          }
        }

        frameNum += 1;
        capturedCount += 1;
        if (maxFrames > 0 && capturedCount >= maxFrames) {
          console.log(`[capture] reached maxFrames=${maxFrames}; stopping.`);
          break;
        }
      }

      tick += 1;
      const targetNs = t0 + BigInt(tick) * intervalNs;
      const waitNs = targetNs - process.hrtime.bigint();
      if (waitNs > 0n) {
        await new Promise((r) => setTimeout(r, Number(waitNs / 1_000_000n)));
      }
    }
  } finally {
    await browser.close();
  }

  return { activePhase, capturedCount, framesDir: resolvedFramesDir };
}

async function main() {
  const args = process.argv.slice(2);
  const opts = {};
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === '--url' && args[i + 1]) opts.dashboardUrl = args[++i];
    else if (args[i] === '--out-dir' && args[i + 1]) opts.framesDir = args[++i];
    else if (args[i] === '--interval' && args[i + 1]) opts.intervalSec = Number(args[++i]);
    else if (args[i] === '--scp' && args[i + 1]) opts.scpTarget = args[++i];
    else if (args[i] === '--ssh-port' && args[i + 1]) opts.sshPort = args[++i];
    else if (args[i] === '--remote-dir' && args[i + 1]) opts.remoteDir = args[++i];
    else if (args[i] === '--max-frames' && args[i + 1]) opts.maxFrames = Number(args[++i]);
    else if (args[i] === '--phase' && args[i + 1]) opts.phaseOverride = args[++i];
    else if (args[i] === '--no-scp') opts.scpTarget = '';
    else if (args[i] === '--wait') opts.waitForPhase = true;
  }
  await runCaptureLoop(opts);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    console.error(`[capture] FATAL: ${err.message}`);
    process.exit(1);
  });
}
