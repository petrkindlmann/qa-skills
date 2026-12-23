# How long until the database lists it? (measured 2026-12-23)

For every high or critical npm and Composer advisory that GitHub's reviewed database published
between 1 October and 23 December 2026, the time between the project publishing its own advisory
and GitHub's review date.

| | npm | Composer |
|---|---|---|
| Advisories measured | 377 | 59 |
| Median delay | 21.8 days | 89.0 days |
| Within one day | 2 | 0 |
| More than 7 days | 314 | 57 |
| More than 30 days | 145 | 44 |
| Longest | 176 days | 150 days |
| Left out: no project advisory linked | 25 | 3 |

Popular npm packages are not spared. For the 86 packages with at least a million weekly downloads
(`npm-weekly-downloads.json`, fetched the same day) there were 220 advisories: median 18.0 days,
none within a day, 168 over 7 days, 59 over 30.

`measure.py` reads dates, ids, severity and package names with an authenticated `gh`;
`data.json` is its output.

## What it does not show

- It is the delay of GitHub's database, which `npm audit` and Dependabot use. `composer audit`
  reads Packagist, which also takes advisories straight from the projects. All 22 Laravel
  advisories of 3 and 4 December were listed there on 23 December. Its `reportedAt` matched the
  project's date for 4 of the 22, so what that field records is unclear and no delay is given.
- Only advisories that did reach the database are counted. Those still waiting are not, so the
  real delay is longer.
- Sampling by listing date favours long waits. Counting only the advisories that projects
  published from 1 October on gives a median of 9.7 days for npm (169 advisories), and that
  figure is too short, because the slow ones are not listed yet.
- What `npm audit` printed on a past day was not observed. It is inferred from the listing date.
- Seven of the 188 npm packages have no download count here, so they are not in the popular group.
