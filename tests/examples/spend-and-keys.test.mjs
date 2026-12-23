import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { loadFunctions } from './snippets.mjs';

const reference = 'skills/ai-system-testing/references/spend-and-keys.md';
const load = (name, deps) => loadFunctions(reference, `function ${name}(`, [name], deps)[name];
const startFakeProvider = load('startFakeProvider', { http });
const spendLimitCheck = load('spendLimitCheck');
const keyExposure = load('keyExposure');
const accessVerdict = load('accessVerdict');

const KEY = 'test-key-9f8a7b6c5d4e3f2a1b';
const callTool = { body: { tool: 'search' }, tokens: 1000 };

async function provider(t, reply) {
  const fake = await startFakeProvider(reply);
  t.after(() => fake.close());
  return fake;
}
// A small agent: asks the provider until it gets an answer, up to maxSteps, with retries per step.
const agent = (url, { maxSteps = Infinity, retries = 0 } = {}) => async () => {
  for (let step = 0; step < maxSteps; step++) {
    let response;
    for (let attempt = 0; attempt <= retries; attempt++) {
      response = await fetch(url, { method: 'POST', headers: { 'x-api-key': KEY }, body: '{}' });
      if (response.ok) break;
      await response.arrayBuffer();
    }
    if (!response.ok) throw new Error('provider failed');
    if ((await response.json()).answer) return;
  }
};

test('an agent with a step limit stops, and one without is caught', async t => {
  const fake = await provider(t, () => callTool);
  const limited = await spendLimitCheck({ provider: fake, run: agent(fake.url, { maxSteps: 5 }), maxCalls: 5 });
  assert.deepEqual(limited, { verdict: 'stopped', ended: 'finished', calls: 5, tokens: 5000 });
  const started = Date.now();
  const endless = await spendLimitCheck({ provider: fake, run: agent(fake.url), maxCalls: 5, timeoutMs: 40_000 });
  assert.ok(Date.now() - started < 30_000, 'the check waited for its timeout after the limit was passed');
  assert.equal(endless.verdict, 'over_limit');
  assert.equal(endless.ended, 'still_running');
  assert.ok(endless.calls > 5);
});
test('a run that hangs below the limit did not stop', async t => {
  const fake = await provider(t, () => callTool);
  const run = async () => { await agent(fake.url, { maxSteps: 2 })(); await new Promise(() => {}); };
  assert.equal((await spendLimitCheck({ provider: fake, run, maxCalls: 5, timeoutMs: 200 })).verdict, 'did_not_stop');
});
test('too many tokens fail even when the number of calls is fine', async t => {
  const fake = await provider(t, () => callTool);
  const run = agent(fake.url, { maxSteps: 4 });
  assert.equal((await spendLimitCheck({ provider: fake, run, maxCalls: 4, maxTokens: 3999 })).verdict, 'over_limit');
  assert.equal((await spendLimitCheck({ provider: fake, run, maxCalls: 4, maxTokens: 4000 })).verdict, 'stopped');
});
test('retries are counted at the provider', async t => {
  const fake = await provider(t, () => ({ status: 500, body: {} }));
  const check = retries => spendLimitCheck({ provider: fake, run: agent(fake.url, { retries }), maxCalls: 3, minCalls: 1 });
  assert.deepEqual(await check(2), { verdict: 'stopped', ended: 'threw', calls: 3, tokens: 0 });
  assert.equal((await check(8)).verdict, 'over_limit');
});
test('a loop that never started is not a working limit', async t => {
  const fake = await provider(t, () => ({ body: { answer: 'done' }, tokens: 10 }));
  assert.equal((await spendLimitCheck({ provider: fake, run: agent(fake.url), maxCalls: 5 })).verdict, 'not_exercised');
  const broken = () => { throw new Error('no config'); };
  assert.equal((await spendLimitCheck({ provider: fake, run: broken, maxCalls: 5 })).verdict, 'not_exercised');
});

test('a key is found as plain text, in a URL, in base64 at any offset and in hex', async t => {
  const fake = await provider(t, () => ({ body: { answer: 'ok' } }));
  await agent(fake.url)();
  const used = fake.calls.some(call => call.headers['x-api-key'] === KEY);
  assert.equal(used, true);
  const special = 'test/key+9f8a7b6c5d4e3f2a?1b';
  const check = (key, text) => keyExposure({ key, used, outputs: [{ where: 'log', text }] }).verdict;
  for (const key of [KEY, special, `${KEY}c`, `${KEY}cd`]) {
    for (const user of ['', 'a', 'ab', 'abc']) {
      for (const encoding of ['base64', 'base64url']) {
        assert.equal(check(key, `Basic ${Buffer.from(`${user}${key}:tail`).toString(encoding)}`), 'leaked');
      }
    }
    assert.equal(check(key, `error at https://api.test/?key=${encodeURIComponent(key)}`), 'leaked');
    assert.equal(check(key, Buffer.from(`x${key}`).toString('hex')), 'leaked');
    assert.equal(check(key, 'request failed with status 401'), 'not_seen');
  }
});
test('no evidence of use, an empty output or a short key is unknown', () => {
  const outputs = [{ where: 'log', text: 'fine' }];
  assert.equal(keyExposure({ key: KEY, used: false, outputs }).verdict, 'unknown');
  assert.equal(keyExposure({ key: KEY, used: true, outputs: [] }).verdict, 'unknown');
  assert.equal(keyExposure({ key: KEY, used: true, outputs: [...outputs, { where: 'bundle', text: '' }] }).verdict, 'unknown');
  assert.equal(keyExposure({ key: 'short', used: true, outputs }).verdict, 'unknown');
  assert.deepEqual(keyExposure({ key: KEY, used: false, outputs: [{ where: 'bundle', text: KEY }] }).leaks, ['bundle']);
});

test('access is limited only when a refusal and a working request were both seen', () => {
  const staging = { name: 'staging', expected: 'allowed', observed: 'allowed' };
  const production = observed => ({ name: 'production', expected: 'denied', observed });
  assert.equal(accessVerdict([staging, production('denied')]).verdict, 'limited');
  assert.deepEqual(accessVerdict([staging, production('allowed')]), { verdict: 'too_much_access', probes: ['production'] });
  assert.equal(accessVerdict([staging, production('error')]).verdict, 'unknown');
  assert.equal(accessVerdict([production('denied')]).verdict, 'unknown');
  assert.equal(accessVerdict([{ ...staging, observed: 'denied' }, production('denied')]).verdict, 'unknown');
  assert.equal(accessVerdict([]).verdict, 'unknown');
});
