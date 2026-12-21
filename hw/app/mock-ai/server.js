'use strict';

const http = require('node:http');
const { randomBytes } = require('node:crypto');

const PORT = Number(process.env.PORT || 8101);
const API_KEY = process.env.AI_API_KEY || 'mock-only-key';
const DELAY_MS = Math.max(0, Number(process.env.MOCK_DELAY_MS || 200));
const CLASS_NAMES = ['Hardhat', 'Mask', 'NO-Hardhat', 'NO-Mask', 'NO-Safety Vest', 'Person', 'Safety Cone', 'Safety Vest', 'machinery', 'vehicle'];
const MAX_BODY = 32 * 1024 * 1024;

function parseMultipart(contentType, body) {
  const match = /boundary=(?:"([^"]+)"|([^;]+))/i.exec(contentType || '');
  if (!match) return null;
  const boundary = `--${(match[1] || match[2]).trim()}`;
  const data = body.toString('latin1');
  for (const part of data.split(boundary)) {
    const split = part.indexOf('\r\n\r\n');
    if (split < 0) continue;
    const headers = part.slice(0, split);
    const disposition = /content-disposition:\s*form-data;([^\r\n]+)/i.exec(headers);
    if (!disposition || !/\bname="file"/i.test(disposition[1])) continue;
    const fileMatch = /\bfilename="([^"]*)"/i.exec(disposition[1]);
    if (!fileMatch) return null;
    return { filename: fileMatch[1], bytes: Buffer.from(part.slice(split + 4).replace(/\r\n--?\s*$/, ''), 'latin1') };
  }
  return null;
}

function countsFromFilename(filename) {
  const match = /(?:^|[^a-z0-9])p(\d+)_nh(\d+)_nm(\d+)_nv(\d+)(?:[^a-z0-9]|$)/i.exec(filename);
  return match ? { P: Number(match[1]), NH: Number(match[2]), NM: Number(match[3]), NV: Number(match[4]) } : { P: 3, NH: 0, NM: 0, NV: 0 };
}

function detect(filename) {
  const counts = countsFromFilename(filename);
  const classes = { Person: counts.P, 'NO-Hardhat': counts.NH, 'NO-Mask': counts.NM, 'NO-Safety Vest': counts.NV };
  const boxes = [];
  for (const cls of CLASS_NAMES) {
    for (let i = 0; i < (classes[cls] || 0); i += 1) {
      boxes.push({ cls, conf: 0.9134, xyxy: [12 + i, 40, 118 + i, 96] });
    }
  }
  return { raw: { boxes, conf_threshold: 0.25, imgsz: 640 }, answer: counts };
}

function createServer({ apiKey = API_KEY, delayMs = DELAY_MS } = {}) {
  return http.createServer((req, res) => {
    const requestId = randomBytes(16).toString('hex');
    res.setHeader('X-Request-Id', requestId);
    res.setHeader('X-Upstream', `${req.socket.localAddress}:${req.socket.localPort}`);
    if (req.method !== 'POST' || req.url !== '/v1/detect') {
      res.writeHead(404, { 'content-type': 'application/json' });
      return res.end(JSON.stringify({ error: 'not found' }));
    }
    if (req.headers.authorization !== `Bearer ${apiKey}`) {
      res.writeHead(401, { 'content-type': 'application/json' });
      return res.end(JSON.stringify({ error: 'unauthorized' }));
    }
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        res.writeHead(413, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ error: 'payload too large' }));
        req.destroy();
      } else chunks.push(chunk);
    });
    req.on('end', () => {
      if (res.writableEnded) return;
      const file = parseMultipart(req.headers['content-type'], Buffer.concat(chunks));
      if (!file || !file.filename) {
        res.writeHead(400, { 'content-type': 'application/json' });
        return res.end(JSON.stringify({ error: 'expected multipart file field' }));
      }
      const attempt = req.headers['x-attempt'];
      const poison = /poison/i.test(file.filename);
      const fail2 = /fail2/i.test(file.filename) && (attempt === '1' || attempt === '2');
      setTimeout(() => {
        if (poison || fail2) {
          res.writeHead(500, { 'content-type': 'application/json' });
          return res.end(JSON.stringify({ error: poison ? 'poison file' : 'simulated first attempts failure' }));
        }
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify(detect(file.filename)));
      }, delayMs);
    });
  });
}

if (require.main === module) createServer().listen(PORT, '0.0.0.0', () => process.stdout.write(`mock-ai listening on ${PORT}\n`));
module.exports = { createServer, countsFromFilename, detect, parseMultipart };
