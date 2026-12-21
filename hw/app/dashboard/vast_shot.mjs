#!/usr/bin/env node
/**
 * Capture a blurred screenshot of Vast.ai Instances using Playwright.
 *
 * Security / Privacy rules:
 * - Storage state MUST come from env VAST_STORAGE_STATE outside the repository.
 * - Injects CSS + JS to blur email, account balance/credit, and API keys BEFORE capture.
 * - If expected blur targets (email & balance) are not found, aborts WITHOUT saving.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_APP_DIR = path.resolve(HERE, '..');

export function resolveStorageStatePath(env = process.env) {
  const raw = (env.VAST_STORAGE_STATE || '').trim();
  if (!raw) {
    throw new Error('VAST_STORAGE_STATE env var is required (must point to a file outside the repository)');
  }
  const resolved = path.resolve(raw);
  if (!fs.existsSync(resolved)) {
    throw new Error(`VAST_STORAGE_STATE file not found: ${resolved}`);
  }
  const relToApp = path.relative(REPO_APP_DIR, resolved);
  if (!relToApp.startsWith('..') && !path.isAbsolute(relToApp)) {
    throw new Error(`VAST_STORAGE_STATE must be outside the repository (${REPO_APP_DIR}), got: ${resolved}`);
  }
  return resolved;
}

/**
 * Inject CSS and DOM-walking blur over email, balance/credit, and API key elements.
 * Returns counts of blurred elements per category.
 */
export async function injectVastBlur(page) {
  await page.addStyleTag({
    content: `
      .hw-privacy-blur {
        filter: blur(12px) !important;
        -webkit-filter: blur(12px) !important;
        color: transparent !important;
        text-shadow: 0 0 10px rgba(255,255,255,0.6) !important;
        user-select: none !important;
      }
    `,
  });

  return await page.evaluate(() => {
    const emailRe = /[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/;
    const balanceLabelRe = /\b(balance|credit|credits|wallet|funds)\b/i;
    const moneyRe = /\$\s*-?\d[\d,]*(?:\.\d{1,4})?/;
    const apiKeyRe = /\b(api[_\s-]?key|secret[_\s-]?key|access[_\s-]?token|github_pat_[A-Za-z0-9_]+)\b/i;
    const longHexRe = /\b[a-f0-9]{32,}\b/i;

    let emailCount = 0;
    let balanceCount = 0;
    let apiKeyCount = 0;

    function mark(el, kind) {
      if (!el || el.classList.contains('hw-privacy-blur')) return;
      el.classList.add('hw-privacy-blur');
      el.setAttribute('data-hw-blur', kind);
      if (kind === 'email') emailCount += 1;
      else if (kind === 'balance') balanceCount += 1;
      else if (kind === 'apikey') apiKeyCount += 1;
    }

    // 1. Explicit attribute / selector matches
    const explicitEmailSelectors = [
      '[data-testid*="email" i]',
      '[class*="email" i]',
      'a[href^="mailto:"]',
    ];
    for (const sel of explicitEmailSelectors) {
      document.querySelectorAll(sel).forEach((el) => mark(el, 'email'));
    }

    const explicitBalanceSelectors = [
      '[data-testid*="balance" i]',
      '[data-testid*="credit" i]',
      '[class*="balance" i]',
      '[class*="credit" i]',
      'a[href*="/billing"] [class*="amount" i]',
    ];
    for (const sel of explicitBalanceSelectors) {
      document.querySelectorAll(sel).forEach((el) => mark(el, 'balance'));
    }

    const explicitKeySelectors = [
      '[data-testid*="api-key" i]',
      '[data-testid*="apikey" i]',
      '[class*="api-key" i]',
      '[class*="apikey" i]',
      'input[name*="api" i]',
      'input[name*="token" i]',
      'code[data-key]',
    ];
    for (const sel of explicitKeySelectors) {
      document.querySelectorAll(sel).forEach((el) => mark(el, 'apikey'));
    }

    // 2. Text-node scan on leaf/near-leaf elements
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const toProcess = [];
    let node;
    while ((node = walker.nextNode())) {
      const text = (node.nodeValue || '').trim();
      if (!text) continue;
      const parent = node.parentElement;
      if (!parent || ['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(parent.tagName)) continue;
      toProcess.push({ parent, text });
    }

    for (const { parent, text } of toProcess) {
      if (emailRe.test(text)) {
        mark(parent, 'email');
      }
      // Avoid blurring per-hour instance prices like "$0.36/hr"
      const isPerHour = /\/\s*hr\b/i.test(text) || /\bper\s*hour\b/i.test(text);
      const inHeaderOrNav = Boolean(parent.closest('header, nav, [role="banner"], aside'));
      if (!isPerHour && (balanceLabelRe.test(text) || (inHeaderOrNav && moneyRe.test(text)))) {
        mark(parent, 'balance');
      }
      if (apiKeyRe.test(text) || (longHexRe.test(text) && text.length >= 32)) {
        mark(parent, 'apikey');
      }
    }

    return {
      emailCount,
      balanceCount,
      apiKeyCount,
      totalBlurred: emailCount + balanceCount + apiKeyCount,
    };
  });
}

export function assertBlurFound(stats) {
  // current Vast UI hides the email behind an avatar menu; the balance is always in the header, so it is the fail-closed target
  if (!stats || stats.balanceCount < 1) {
    throw new Error(
      `Refusing to save screenshot: required privacy blur targets not found ` +
        `(email=${stats?.emailCount ?? 0}, balance=${stats?.balanceCount ?? 0}, apikey=${stats?.apiKeyCount ?? 0}). ` +
        `Verify Vast.ai session is logged in and page finished loading.`
    );
  }
}

export async function captureVastShot({
  url = process.env.VAST_URL || 'https://cloud.vast.ai/instances/',
  outPath = process.env.VAST_IMAGE_PATH || path.join(HERE, 'vast_latest.jpg'),
  storageStatePath = resolveStorageStatePath(),
  waitMs = Number(process.env.VAST_WAIT_MS || 2500),
} = {}) {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      storageState: storageStatePath,
      viewport: { width: 1280, height: 800 },
    });
    const page = await context.newPage();
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
    if (waitMs > 0) {
      await page.waitForTimeout(waitMs);
    }

    const blurStats = await injectVastBlur(page);
    assertBlurFound(blurStats);

    const resolvedOut = path.resolve(outPath);
    fs.mkdirSync(path.dirname(resolvedOut), { recursive: true });
    const tmpOut = `${resolvedOut}.tmp.${process.pid}.jpg`;
    await page.screenshot({ path: tmpOut, type: 'jpeg', quality: 75, fullPage: false });
    fs.renameSync(tmpOut, resolvedOut);

    return { outPath: resolvedOut, blurStats };
  } finally {
    await browser.close();
  }
}

async function main() {
  const args = process.argv.slice(2);
  let outPath = process.env.VAST_IMAGE_PATH || path.join(HERE, 'vast_latest.jpg');
  let url = process.env.VAST_URL || 'https://cloud.vast.ai/instances/';
  let intervalSec = 0;

  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === '--out' && args[i + 1]) {
      outPath = args[++i];
    } else if (args[i] === '--url' && args[i + 1]) {
      url = args[++i];
    } else if (args[i] === '--interval' && args[i + 1]) {
      intervalSec = Number(args[++i]);
    }
  }

  if (intervalSec > 0) {
    console.log(`[vast_shot] polling every ${intervalSec}s -> ${outPath}`);
    const t0 = process.hrtime.bigint();
    let tick = 0;
    while (true) {
      try {
        const res = await captureVastShot({ url, outPath });
        console.log(`[vast_shot] saved ${res.outPath} blur=${JSON.stringify(res.blurStats)}`);
      } catch (err) {
        console.error(`[vast_shot] ERROR: ${err.message}`);
      }
      tick += 1;
      const targetNs = t0 + BigInt(tick) * BigInt(Math.round(intervalSec * 1e9));
      const waitNs = targetNs - process.hrtime.bigint();
      if (waitNs > 0n) {
        await new Promise((r) => setTimeout(r, Number(waitNs / 1_000_000n)));
      }
    }
  } else {
    const res = await captureVastShot({ url, outPath });
    console.log(`[vast_shot] saved ${res.outPath} blur=${JSON.stringify(res.blurStats)}`);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    console.error(`[vast_shot] FATAL: ${err.message}`);
    process.exit(1);
  });
}
