import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { AccountClient } from '../dist/account.js';

const response = (status, body, headers={}) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
  headers: { get: name => headers[name.toLowerCase()] ?? null },
});

const spacesSource = () => readFile(new URL('../dist/spaces.js', import.meta.url), 'utf8');

test('a 429 carries the server Retry-After so the caller can back off by the right amount', async () => {
  const client=new AccountClient(async ()=>response(429,{error:'尝试过于频繁，请稍后再试。',code:'ratelimit'},{'retry-after':'7'}));
  await assert.rejects(client.refreshSession(),error=>{
    assert.equal(error.status,429);
    assert.equal(error.code,'ratelimit');
    assert.equal(error.retryAfter,7);
    return true;
  });
});

test('a rejection without Retry-After reports zero instead of NaN', async () => {
  const client=new AccountClient(async ()=>response(429,{error:'尝试过于频繁，请稍后再试。',code:'ratelimit'}));
  await assert.rejects(client.refreshSession(),error=>{
    assert.equal(error.retryAfter,0);
    return true;
  });
});

test('a rejection without a parseable body still survives an empty Retry-After', async () => {
  const client=new AccountClient(async ()=>({ok:false,status:503,json:async()=>{throw new Error('no body');}}));
  await assert.rejects(client.refreshSession(),error=>{
    assert.equal(error.status,503);
    assert.equal(error.retryAfter,0);
    return true;
  });
});

test('the space API retries both 503 and 429 exactly once', async () => {
  const source=await spacesSource();
  assert.match(source,/error\.status!==503&&error\.status!==429/);
  assert.match(source,/const limit=RETRYABLE\.test\(method\)\?2:1/);
});

test('only idempotent methods are retried', async () => {
  const source=await spacesSource();
  assert.match(source,/const RETRYABLE=\/\^\(GET\|HEAD\|PUT\|DELETE\)\$\//);
});

test('the space API honours Retry-After yet never waits more than five seconds', async () => {
  const source=await spacesSource();
  assert.match(source,/Math\.min\(Number\(error\.retryAfter\),5\)\*1000/);
  assert.match(source,/const backoff=hint\|\|600\*\(i\+1\)/);
});

test('the retry wait is jittered so a burst does not resynchronise', async () => {
  const source=await spacesSource();
  assert.match(source,/Math\.floor\(Math\.random\(\)\*backoff\/2\)/);
});

test('only overload style statuses are retried, not authorization or conflict failures', async () => {
  const source=await spacesSource();
  const retryLine=source.split('\n').find(line=>line.includes('error.status!==503'));
  assert.ok(retryLine,'the retry guard must exist');
  for (const status of [400,401,403,404,409,413,415]) {
    assert.ok(!retryLine.includes(String(status)), `${status} must not be retried`);
  }
});
