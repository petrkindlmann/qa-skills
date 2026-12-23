# Advisory Response: Does This One Affect Us?

A vulnerability is in the news, or a scanner is green and somebody still asks. This turns a
CVE or a headline into one of four answers, with the evidence behind it, and then proves the fix.

| Verdict | Meaning | Next |
|---|---|---|
| `affected` | An affected version runs somewhere, and the advisory's condition holds there | Update now, then prove it |
| `not_exposed` | An affected version runs, but the condition was observed to be off | Update anyway; a setting changes more easily than a version |
| `not_affected` | Every observed version is outside the affected ranges | Record the evidence and close |
| `unknown` | Something was not observed or could not be read | Name what is missing; never close on it |

Versions, settings and the vendor's fix answer the question. Do not download or run published
exploit code to answer it. If the owner wants proof beyond this, that is an authorised
penetration test with its own scope. Check only systems the user owns or runs.

## 1. Read the source, not the headline

Find the project's own advisory. Take four things from it: affected ranges, fixed version per
branch, the condition (a setting, a module, a platform), and the workaround. Projects write ranges
freehand (`>=8.3.0,<=8.3.6` with `8.3.7` in a separate field), so read them yourself and do not
parse them: the lower bound is `from`, the patched version is `fixed`, and no patch yet is `null`.

| Source | Covers | Blind spot |
|---|---|---|
| The project's own advisory page | That project, first | You have to know to look |
| `npm audit`, Dependabot | npm packages in GitHub's reviewed database | Lists an advisory after GitHub reviews it |
| OSV-Scanner | Lockfiles, and distribution packages in images | npm and Composer entries mostly come from the same GitHub database |
| `composer audit` | Composer packages, from Packagist, which also reads project advisories | PHP itself is not a Composer package |
| CISA's exploited list | Bugs with evidence of exploitation | A small share of all bugs |

The delay is real. Of 377 high and critical npm advisories that GitHub's database listed between
1 October and 23 December 2026, half took more than 21 days after the project published its own,
and 145 took more than 30 (`docs/evidence/advisory-delay-2026-12-23/` in the repository). A clean
scan of a new advisory means "not listed yet" as often as it means "safe".

```bash
# A project's own advisories, before any database has them
gh api repos/vitejs/vite/security-advisories \
  --jq '.[] | [.published_at, .severity, .cve_id, .summary] | @tsv'

# Is it known to be exploited?
curl -s https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json |
  jq '.vulnerabilities[] | select(.cveID == "CVE-2026-140097") | {dateAdded, dueDate}'
```

## 2. Observe what runs

A `package.json` range, a Dockerfile tag and a CLI are not the running version. Look in every
place it is deployed, developer machines and CI images included.

| What | Command | Trap |
|---|---|---|
| npm package | `npm ls vite --all` | Several copies can be installed |
| Composer package | `composer show --locked laravel/framework` | The lockfile is not what was deployed |
| PHP behind a website | `php-fpm -v` inside the running container | `php -v` is the CLI and can be another build |
| Node | `node -p process.version` in the running container | The host's Node is irrelevant |
| Distribution package | `dpkg -s php8.4-fpm`, `apk info -v` | Fixes are backported: the version stays old, the revision changes |

Then observe the condition itself. For "exposed to the network", read the listening address
(`lsof -nP -iTCP:5173 -sTCP:LISTEN`: `127.0.0.1` is local, `*` is not). For "requires module X"
or "when setting Y is on", read the running configuration (`php-fpm -i`, `php-fpm -m`), not
the file you expect it to load.

## 3. Decide

```ts
type Version = [number, number, number];
// exposed: true when the advisory has no condition or it was seen to hold,
// false when it was seen to be off, left out when nobody looked.
type Observation = { where: string; version: string; exposed?: boolean };
// from <= version < fixed. fixed: null says the project has not released a fix.
type AffectedRange = { from: string; fixed: string | null };

function parseVersion(text: string): Version | null {
  const match = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(String(text ?? '').trim());
  return match ? [Number(match[1]), Number(match[2]), Number(match[3])] : null;
}

function compareVersions(a: Version, b: Version): number {
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
}

export function advisoryVerdict({ observed, affected }: {
  observed: Observation[]; affected: AffectedRange[];
}) {
  const ranges = (affected ?? []).map(range => ({
    from: parseVersion(range.from), fixed: range.fixed === null ? null : parseVersion(range.fixed),
    open: range.fixed === null,
  }));
  if (!ranges.length || ranges.some(r => !r.from || (!r.open && (!r.fixed || compareVersions(r.from, r.fixed) >= 0)))) {
    return { verdict: 'unknown', reason: 'affected ranges are missing or unreadable', places: [] };
  }
  if (!observed?.length) {
    return { verdict: 'unknown', reason: 'no running version was observed', places: [] };
  }

  const places = observed.map(({ where, version, exposed }) => {
    const parsed = parseVersion(version);
    if (!parsed) return { where, version, status: 'unreadable_version' };
    const inRange = ranges.some(r => compareVersions(parsed, r.from!) >= 0
      && (r.open || compareVersions(parsed, r.fixed!) < 0));
    if (!inRange) return { where, version, status: 'outside_range' };
    if (exposed === true) return { where, version, status: 'exposed' };
    return { where, version, status: exposed === false ? 'condition_off' : 'condition_not_checked' };
  });

  const has = (...statuses: string[]) => places.some(place => statuses.includes(place.status));
  if (has('exposed')) return { verdict: 'affected', reason: 'an affected version runs with the condition met', places };
  if (has('unreadable_version', 'condition_not_checked')) {
    return { verdict: 'unknown', reason: 'a version or condition was not established', places };
  }
  if (has('condition_off')) return { verdict: 'not_exposed', reason: 'affected version, condition observed off', places };
  return { verdict: 'not_affected', reason: 'every observed version is outside the affected ranges', places };
}
```

A version with a distribution suffix (`8.4.16-1~deb13u1`) is `unreadable_version` on purpose:
upstream ranges do not apply to a backported package. Look it up in the distribution's own
tracker, or query OSV with the distribution as the ecosystem.

## 4. Runtimes: PHP and Node

Package audits do not cover the interpreter. The official PHP Docker image compiles PHP from
source, so there is no distribution package for an image scanner to match either. PHP and Node
publish release feeds that mark security releases, which needs no vulnerability database.

```ts
type Release = { version: string; security: boolean };

export function phpReleases(feed: Record<string, { tags?: string[] }>): Release[] {
  return Object.entries(feed).map(([version, release]) =>
    ({ version, security: (release.tags ?? []).includes('security') }));
}

export function nodeReleases(index: { version: string; security: boolean }[]): Release[] {
  return index.map(({ version, security }) => ({ version, security: security === true }));
}

// supported: branches that still get security fixes, such as ['8.4', '8.5'] or ['24', '26'].
export function runtimeSecurityGap({ running, releases, supported }: {
  running: string; releases: Release[]; supported: string[];
}) {
  const numbers = (text: string) => /^v?(\d+)\.(\d+)\.(\d+)$/.exec(String(text ?? '').trim())?.slice(1).map(Number);
  const newer = (a: number[], b: number[]) => (a[0] - b[0] || a[1] - b[1] || a[2] - b[2]) > 0;
  const current = numbers(running);
  if (!current) return { verdict: 'unknown', reason: 'running version is unreadable', missed: [] };
  if (!supported?.length) return { verdict: 'unknown', reason: 'no list of supported branches', missed: [] };

  const parts = supported[0].split('.').length;
  const branch = (version: number[]) => version.slice(0, parts).join('.');
  if (!supported.includes(branch(current))) {
    return { verdict: 'unsupported', reason: `${branch(current)} no longer gets security fixes`, missed: [] };
  }

  const sameBranch = (releases ?? []).flatMap(release => {
    const version = numbers(release.version);
    return version && branch(version) === branch(current) ? [{ ...release, parsed: version }] : [];
  });
  const missed = sameBranch.filter(release => release.security && newer(release.parsed, current))
    .map(release => release.version);
  if (missed.length) return { verdict: 'behind', reason: `${missed.length} security releases missed`, missed };
  if (!sameBranch.some(release => !newer(release.parsed, current) && !newer(current, release.parsed))) {
    return { verdict: 'unknown', reason: 'running version is not in the feed', missed: [] };
  }
  return { verdict: 'current', reason: 'no newer security release on this branch', missed: [] };
}
```

```bash
# PHP: releases of one branch, and the branches that are still supported
curl -s 'https://www.php.net/releases/index.php?json&max=100&version=8.4'
curl -s 'https://www.php.net/releases/index.php?json' | jq '."8".supported_versions'
# Node: every release, and the end date of each branch
curl -s https://nodejs.org/dist/index.json
curl -s https://raw.githubusercontent.com/nodejs/Release/main/schedule.json
```

Use this for upstream builds: official images, Homebrew, a compiled PHP. A distribution's PHP
reports the old upstream version with fixes backported, so it would come out `behind` wrongly.
`behind` says a security release was missed. Whether its bugs reach this application is step 3.

## 5. Fix, then prove it

1. **Update to the fixed version of your own branch** and commit the lockfile or image digest.
   If the advisory's text and its version field disagree, take the higher version.
2. **Observe again.** Redeploy, repeat step 2 in every place, and feed the new versions to
   `advisoryVerdict`. A merged pull request is not a deployed fix; PHP-FPM keeps the old binary
   until it restarts.
3. **Run the application's own tests on the update.** Security releases change behaviour.
   Laravel's December 2026 fixes touched validation rules, signed URLs and mass assignment, so
   those are the tests that matter there. Where none exists, write a regression test for your own
   rule before you update, and see it pass on both versions.
4. **If there is no fix yet, or only a workaround is possible,** test the workaround: assert that the setting is off or
   the port is closed, in CI, so the next config change cannot silently undo it.
5. **If CISA lists it as exploited and you were `affected`,** updating is not the end. Hand it to
   whoever owns incidents to look for signs of a break-in, and rotate secrets that process could read.

## What to report

The advisory link and its date, each place with its observed version and command, the condition
and how it was observed, the verdict, and after the fix the same table again. List the places
nobody could check. `not_affected` covers the places that were looked at, on that day.
