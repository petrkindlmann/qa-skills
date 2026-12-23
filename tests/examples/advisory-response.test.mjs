import test from 'node:test';
import assert from 'node:assert/strict';
import { loadFunctions } from './snippets.mjs';

const reference = 'skills/security-testing/references/advisory-response.md';
const { advisoryVerdict } = loadFunctions(reference, 'function advisoryVerdict(', ['advisoryVerdict']);
const { phpReleases, nodeReleases, runtimeSecurityGap } = loadFunctions(reference, 'function runtimeSecurityGap(',
  ['phpReleases', 'nodeReleases', 'runtimeSecurityGap']);

// Ranges from Vite's advisory GHSA-p4f5-76q4-ffq7.
const affected = [
  { from: '8.3.0', fixed: '8.3.7' }, { from: '8.2.0', fixed: '8.2.5' }, { from: '8.0.0', fixed: '8.1.7' },
  { from: '7.0.0', fixed: '7.3.8' }, { from: '4.0.0', fixed: '6.4.6' },
];
const verdict = (...observed) => advisoryVerdict({ observed, affected }).verdict;

test('an affected version with the condition met is affected, and the fixed one is not', () => {
  assert.equal(verdict({ where: 'ci', version: '8.3.6', exposed: true }), 'affected');
  assert.equal(verdict({ where: 'ci', version: '8.3.7', exposed: true }), 'not_affected');
});
test('each branch is held to its own fixed version', () => {
  assert.equal(verdict({ where: 'ci', version: '7.3.8', exposed: true }), 'not_affected');
  assert.equal(verdict({ where: 'ci', version: '8.2.4', exposed: true }), 'affected');
  assert.equal(verdict({ where: 'ci', version: '8.1.10', exposed: true }), 'not_affected');
});
test('an unchecked condition is unknown and an observed-off condition is not_exposed', () => {
  assert.equal(verdict({ where: 'laptop', version: '8.3.6' }), 'unknown');
  assert.equal(verdict({ where: 'laptop', version: '8.3.6', exposed: false }), 'not_exposed');
});
test('one affected place decides, and one unread place blocks a clean answer', () => {
  const fixed = { where: 'ci', version: '8.3.7' };
  assert.equal(verdict(fixed, { where: 'demo', version: '6.4.5', exposed: true }), 'affected');
  assert.equal(verdict(fixed, { where: 'demo', version: '^8.3.0' }), 'unknown');
  assert.equal(verdict({ where: 'laptop', version: '8.3.6', exposed: false }, { where: 'demo', version: '' }), 'unknown');
});
test('a distribution version is never compared with upstream ranges', () => {
  const result = advisoryVerdict({ observed: [{ where: 'web', version: '8.4.16-1~deb13u1', exposed: true }],
    affected: [{ from: '8.4.0', fixed: '8.4.29' }] });
  assert.equal(result.verdict, 'unknown');
  assert.equal(result.places[0].status, 'unreadable_version');
});
test('an advisory without a fix covers every later version', () => {
  const unfixed = [{ from: '2.0.0', fixed: null }];
  const at = version => advisoryVerdict({ observed: [{ where: 'ci', version, exposed: true }], affected: unfixed }).verdict;
  assert.equal(at('2.0.0'), 'affected');
  assert.equal(at('9.9.9'), 'affected');
  assert.equal(at('1.9.9'), 'not_affected');
});
test('missing observations and broken ranges cannot become a pass', () => {
  for (const observed of [[], undefined]) assert.equal(advisoryVerdict({ observed, affected }).verdict, 'unknown');
  const observed = [{ where: 'ci', version: '9.0.0' }];
  for (const broken of [[], undefined, [{ from: '8.0.0', fixed: '' }], [{ from: '8.0.0' }], [{ from: '', fixed: null }], [{ from: '8.0.7', fixed: '8.0.0' }]]) {
    assert.equal(advisoryVerdict({ observed, affected: broken }).verdict, 'unknown');
  }
});

// Trimmed from the php.net and nodejs.org feeds of 2026-12-23.
const php = phpReleases({
  '8.4.29': { tags: ['security'] }, '8.4.28': { tags: ['security'] }, '8.4.27': { tags: ['security'] },
  '8.4.26': { tags: ['security'] }, '8.4.25': { tags: [''] }, '8.4.24': { tags: ['security'] },
  '8.6.1': { tags: ['security'] }, '8.6.0': { tags: [] },
});
const supported = ['8.2', '8.3', '8.4', '8.5', '8.6'];
const gap = (running, releases = php, branches = supported) =>
  runtimeSecurityGap({ running, releases, supported: branches });

test('missed security releases are listed for the running branch only', () => {
  assert.deepEqual(gap('8.4.27').missed, ['8.4.29', '8.4.28']);
  assert.equal(gap('8.4.27').verdict, 'behind');
  assert.equal(gap('8.4.29').verdict, 'current');
});
test('a newer ordinary release alone is not a security gap', () => {
  const releases = phpReleases({ '8.4.25': { tags: [''] }, '8.4.24': { tags: ['security'] } });
  assert.equal(gap('8.4.24', releases).verdict, 'current');
});
test('a branch past its support date is unsupported even with no newer release', () => {
  assert.equal(gap('8.1.34', phpReleases({ '8.1.34': { tags: ['security'] } })).verdict, 'unsupported');
});
test('an empty feed, a version outside it and an unreadable version stay unknown', () => {
  assert.equal(gap('8.4.29', []).verdict, 'unknown');
  assert.equal(gap('8.4.30').verdict, 'unknown');
  assert.equal(gap('8.4.16-1~deb13u1').verdict, 'unknown');
  assert.equal(gap('8.4.29', php, []).verdict, 'unknown');
});
test('Node branches are majors', () => {
  const node = nodeReleases([
    { version: 'v26.15.0', security: true }, { version: 'v26.14.0', security: false },
    { version: 'v24.24.0', security: true }, { version: 'v24.23.0', security: false },
  ]);
  assert.deepEqual(gap('v24.23.0', node, ['22', '24', '26']).missed, ['v24.24.0']);
  assert.equal(gap('v26.15.0', node, ['22', '24', '26']).verdict, 'current');
});
