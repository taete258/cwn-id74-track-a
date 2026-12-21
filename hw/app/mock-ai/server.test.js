'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { createServer } = require('./server');

function multipart(filename) {
  const boundary = 'test-boundary';
  const body = `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${filename}"\r\nContent-Type: image/jpeg\r\n\r\nimage-bytes\r\n--${boundary}--\r\n`;
  return { boundary, body };
}
async function request(port, filename, attempt = '1', key = 'test-key') {
  const { boundary, body } = multipart(filename);
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: '/v1/detect', method: 'POST', headers: { Authorization: `Bearer ${key}`, 'X-Attempt': attempt, 'Content-Type': `multipart/form-data; boundary=${boundary}`, 'Content-Length': Buffer.byteLength(body) } }, (res) => {
      let data = ''; res.setEncoding('utf8'); res.on('data', (x) => data += x); res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
    });
    req.on('error', reject); req.end(body);
  });
}

test('returns filename-derived answer, raw boxes, and contract headers', async (t) => {
  const server = createServer({ apiKey: 'test-key', delayMs: 0 });
  await new Promise((r) => server.listen(0, '127.0.0.1', r)); t.after(() => server.close());
  const got = await request(server.address().port, 'p6_nh1_nm0_nv2_a.jpg');
  assert.equal(got.status, 200); assert.match(got.headers['x-request-id'], /^[a-f0-9]{32}$/); assert.ok(got.headers['x-upstream']);
  const data = JSON.parse(got.body); assert.deepEqual(data.answer, { P: 6, NH: 1, NM: 0, NV: 2 });
  assert.equal(data.raw.boxes.length, 9); assert.equal(data.raw.conf_threshold, 0.25); assert.equal(data.raw.imgsz, 640);
});

test('unknown filename uses default counts and wrong key is unauthorized', async (t) => {
  const server = createServer({ apiKey: 'test-key', delayMs: 0 }); await new Promise((r) => server.listen(0, '127.0.0.1', r)); t.after(() => server.close());
  assert.deepEqual(JSON.parse((await request(server.address().port, 'gate.jpg')).body).answer, { P: 3, NH: 0, NM: 0, NV: 0 });
  assert.equal((await request(server.address().port, 'gate.jpg', '1', 'bad')).status, 401);
});

test('fail2 fails on attempts 1 and 2, then succeeds; poison always fails', async (t) => {
  const server = createServer({ apiKey: 'test-key', delayMs: 0 }); await new Promise((r) => server.listen(0, '127.0.0.1', r)); t.after(() => server.close()); const port = server.address().port;
  assert.equal((await request(port, 'p1_nh0_nm0_nv0_fail2.jpg', '1')).status, 500);
  assert.equal((await request(port, 'p1_nh0_nm0_nv0_fail2.jpg', '2')).status, 500);
  assert.equal((await request(port, 'p1_nh0_nm0_nv0_fail2.jpg', '3')).status, 200);
  for (const attempt of ['1', '2', '3']) assert.equal((await request(port, `p1_nh0_nm0_nv0_poison.jpg`, attempt)).status, 500);
});
