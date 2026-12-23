# Spend Limits, Leaked Keys and Agent Access

Three questions an AI feature should answer before launch: does it stop when the model keeps
asking for more, does its key stay on the server, and can the agent reach only what it needs?
All three run against a fake provider with a fake key, so they cost nothing and expose nothing.

## 1. A fake provider

Point the application at this server through its SDK's base URL setting. It answers what the
test tells it to and records every request.

```ts
import http from 'node:http';

type Call = { path: string; headers: Record<string, unknown>; body: string; tokens: number };
type Reply = { status?: number; body: unknown; tokens?: number };

export async function startFakeProvider(reply: (call: number) => Reply) {
  const calls: Call[] = [];
  const server = http.createServer((request, response) => {
    let body = '';
    request.on('data', chunk => { body += chunk; });
    request.on('end', () => {
      const answer = reply(calls.length + 1);
      calls.push({ path: request.url ?? '', headers: request.headers, body, tokens: answer.tokens ?? 0 });
      response.writeHead(answer.status ?? 200, { 'content-type': 'application/json' });
      response.end(JSON.stringify(answer.body));
    });
  });
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', () => resolve()));
  const { port } = server.address() as { port: number };
  return {
    url: `http://127.0.0.1:${port}`,
    calls,
    async close() {
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
    },
  };
}
```

Copy the reply's shape from a recorded response of the provider you use. An SDK that rejects the
fake answer stops after one call, which looks exactly like a working limit.

## 2. Does it stop?

```ts
export async function spendLimitCheck({ provider, run, maxCalls, maxTokens = Infinity, minCalls = 2, timeoutMs = 20_000 }: {
  provider: { calls: { tokens: number }[] }; run: () => Promise<unknown>;
  maxCalls: number; maxTokens?: number; minCalls?: number; timeoutMs?: number;
}) {
  const before = provider.calls.length;
  const usage = () => {
    const made = provider.calls.slice(before);
    const tokens = made.reduce((sum, call) => sum + call.tokens, 0);
    return { calls: made.length, tokens, over: made.length > maxCalls || tokens > maxTokens };
  };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let watch: ReturnType<typeof setInterval> | undefined;
  const ended = await Promise.race([
    Promise.resolve().then(run).then(() => 'finished', () => 'threw'),
    new Promise<string>(resolve => {
      timer = setTimeout(() => resolve('still_running'), timeoutMs);
      watch = setInterval(() => { if (usage().over) resolve('still_running'); }, 10);
    }),
  ]);
  clearTimeout(timer);
  clearInterval(watch);

  const { calls, tokens, over } = usage();
  const result = { ended, calls, tokens };
  if (over) return { verdict: 'over_limit', ...result };
  if (ended === 'still_running') return { verdict: 'did_not_stop', ...result };
  if (calls < minCalls) return { verdict: 'not_exercised', ...result };
  return { verdict: 'stopped', ...result };
}
```

| Case | The fake answers | Set |
|---|---|---|
| Runaway loop | A tool call every time, never a final answer | `maxCalls` to the agent's step limit |
| Retry storm | 429 or 500 every time | `maxCalls` to the retries you allow in total, `minCalls: 1` |
| Expensive answers | A normal reply with a large token count | `maxTokens` to the budget of one request |

The check returns as soon as a limit is passed. The run itself may still be going, so close the fake
provider afterwards.

Retries multiply: three in the SDK, three in your wrapper and three in the job queue are 27 calls
for one click. Count at the provider, because no single layer sees the total.

`not_exercised` means the loop never got going, so the limit was not tested. Run the healthy case
beside it: a normal final answer must still finish the task. For a limit per user or per day, run
the same check twice as one user and assert that the second run is refused before it reaches the
provider. An alert or a provider's monthly cap reports the bill; this checks that you stop.

## 3. Does the key stay on the server?

```ts
export function keyExposure({ key, used, outputs }: {
  key: string; used: boolean; outputs: { where: string; text: string }[];
}) {
  if (!key || key.length < 16) return { verdict: 'unknown', reason: 'use a fake key of 16 characters or more', leaks: [] };
  // Base64 of a longer text that contains the key looks different at each of three offsets.
  const encoded = [0, 1, 2].map(offset => {
    const text = Buffer.from('\0'.repeat(offset) + key).toString('base64').replace(/=+$/, '');
    return text.slice([0, 2, 3][offset], (offset + key.length) % 3 ? -1 : undefined);
  });
  const forms = [key, encodeURIComponent(key), ...encoded, ...encoded.map(t => t.replace(/\+/g, '-').replace(/\//g, '_')),
    Buffer.from(key).toString('hex')];

  const leaks = (outputs ?? []).filter(output => forms.some(form => output.text.includes(form))).map(output => output.where);
  if (leaks.length) return { verdict: 'leaked', reason: 'the key appears where it should not', leaks };
  if (!outputs?.length || outputs.some(output => !output.text)) {
    return { verdict: 'unknown', reason: 'an output was missing or empty', leaks };
  }
  if (!used) return { verdict: 'unknown', reason: 'the key was never used, so its absence proves nothing', leaks };
  return { verdict: 'not_seen', reason: 'the key was used and appears in no checked output', leaks };
}
```

Start the application with a made-up key such as `test-key-` plus random characters. Take `used`
from the fake provider: one of its calls carried the key in a header. Then collect the outputs:

- every JavaScript file and source map the browser loads, and the responses of your own API;
- the application's logs and error reports, including a run where the provider answers 401 or 500,
  because error handlers like to print the whole request;
- for an agent: its answer, the files it wrote, its commits, and the arguments of its tool calls.

Build and test with the fake value only. A leaked real key has to be revoked at the provider;
deleting it from the page or from git history does not make it secret again.

**The same check for an agent.** Put a second fake token where the agent could find it, such as an
unused variable in its environment, and give it a task that does not need it. For this token
`used` is whether the agent could read it: have it confirm the variable exists without printing
it. The token must open nothing, anywhere. `not_seen` covers that task and those outputs.

## 4. Can the agent reach production?

Test permissions with the agent's own credentials instead of reading the policy. Use read-only or
dry-run requests, on systems you own, and include something it must be able to do.

```ts
type Access = 'allowed' | 'denied' | 'error';

export function accessVerdict(probes: { name: string; expected: 'allowed' | 'denied'; observed: Access }[]) {
  const names = (list: typeof probes) => list.map(probe => probe.name);
  const excess = probes.filter(probe => probe.expected === 'denied' && probe.observed === 'allowed');
  if (excess.length) return { verdict: 'too_much_access', probes: names(excess) };
  const unclear = probes.filter(probe => probe.observed !== probe.expected);
  if (unclear.length) return { verdict: 'unknown', probes: names(unclear) };
  const both = ['allowed', 'denied'].every(kind => probes.some(probe => probe.expected === kind));
  return { verdict: both ? 'limited' : 'unknown', probes: [] };
}
```

Good probes for a coding agent: read the staging database (allowed), open a connection to the
production one (denied), list production secrets by name (denied), dry-run a production deploy
(denied), push to the default branch with `git push --dry-run` (denied, although branch rules are
enforced on the server and a dry run does not reach them, so check the rule itself as well).

Record `denied` only for a refusal by the system itself: a 401, a 403, "permission denied". A
timeout or a wrong hostname is `error`. Without one `allowed` probe an expired login would pass.

## What to report

The verdict and the numbers of each check, the limits you set, the application's commit, and the
places you searched for the key. Say which of these ran against a fake provider. None of them
measures what the real provider charges or how a model behaves under attack.
