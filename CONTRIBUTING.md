# Contributing to OpenAmpere

Thanks for wanting to help! OpenAmpere depends on affected owners sharing their devices, bugs and ideas – no
programming skills needed.

Working with an AI coding agent? Point it to [AGENTS.md](AGENTS.md) (Claude Code reads it through `CLAUDE.md`).

## Languages

The repository is in English: code, comments, commits, issues and documentation. The app UI and all user-facing texts
stay German, because the app is made for German system owners: texts in the app must be German and understandable for
non-technical users. Issues and reports in German are welcome and are handled the same way as English ones; the
issue templates are bilingual.

## In short

1. **Issue first, then code.** For anything except typos, please open an issue first or use an existing one. That way
   we agree beforehand whether and how something gets done, and nobody works for nothing.
2. **Small pull requests.** One PR solves one problem. Two small ones are better than one big one.
3. **UI change = screenshots.** Before/after, light and dark, at phone width.
4. **Tests and build must pass.**
5. **No personal data** (names, addresses, locations, IP and MAC addresses, host and tailnet names, serial numbers,
   meter, customer and Marktstammdatenregister numbers, API keys, passwords, tokens) in issues, code, screenshots or
   logs. Plant data that identifies an installation (exact system size, commissioning date, roof orientation) only as
   round values, e.g. "about 10 kWp". Details in [AGENTS.md](AGENTS.md#rules).

## Helping without code

- **Report a bug:** Choose the "Bug report / Fehler melden" template. The version is shown under **Mehr → Über** (More → About).
- **Report a device:** Create a report under **Mehr → Diagnose** (More → Diagnostics) and share it with the "Device
  report / Gerätebericht" template. This is the most important help for supporting more inverters and firmware versions. The
  diagnostics only read and change nothing on the device. How a report becomes a driver or a register fix is described
  in [Writing a driver](docs/writing-a-driver.md#from-a-diagnostics-report-to-a-register-map-and-a-test).
- **Ideas:** "Feature request / Funktionswunsch" template. Above all, describe the problem, not just the solution.
- **Texts and wording:** Unclear wording in the app is a bug – please report it.
- **Translations:** The app can show other languages besides German (**Mehr → Darstellung → Sprache**, More →
  Appearance → Language). English is available as a preview. See [Translating the app](#translating-the-app).

**Security vulnerabilities** must never be reported as a public issue; follow [SECURITY.md](SECURITY.md) instead.

## Translating the app

The app is German by default and can be switched to other languages under **Mehr → Darstellung → Sprache** (More →
Appearance → Language). Texts are referenced by English keys, German is the reference language.

**Web app** (`web/src/locales/<language>/<area>.json`):

- A key is `<area>.<component>.<name>`, e.g. `settings.tariffPage.title`. The areas follow the navigation: `shell`
  (frame, login, updates), `setup`, `overview`, `devices`, `report`, `settings`, plus `common` for words used in many
  places (`common.save`, `common.cancel`). Inside an area file the texts are grouped by component.
- In the code: `t("settings.tariffPage.title")`. Keys are typed: a key that does not exist in German is a build error.
- Values: `t("shell.updates.versionAvailable", { version })` with `"Version {version} ist da"` in the file.
- Plurals: an object instead of a string, chosen by `count`: `{"one": "1 Tag", "other": "{count} Tage"}`.
- A link or bold text inside a sentence: one key for the whole sentence with a placeholder, rendered with
  `tx("…", { link: <a href="…">{t("…")}</a> })`, so every language can put the link where its word order needs it.
  Never split a sentence into several keys.
- The same German word with a different meaning (e.g. "Gespeichert" = stored vs. saved) gets separate keys.
- Numbers, dates and times follow the language: use `LOCALE` from `web/src/i18n.tsx` or the helpers in `format.ts`,
  never a fixed `"de-DE"`.

**Server messages** (`src/openampere/locales/<language>.json`): error messages are written in German in the code and
listed in `de.json` under an English key per module. The web app asks for its language and the API translates the
message on the way out. A new message in the code needs a key in `de.json`; `scripts/i18n_messages.py --missing`
lists the ones without, and the tests check it.

**Website** (`site/locales/<language>/<page>.json`): the pages in `site/pages/` are templates with a placeholder per
text, e.g. `{{index.hero.title}}` (page, section, name; `common.json` holds the header and footer). A value is a whole
sentence and may contain inline HTML such as links. `scripts/build-site.sh` renders German at the root of the site and
every other language under `/<code>/`, with a language switch in the header. A missing text appears in German with a
warning; a key missing in German fails the build. To add a language, copy `site/locales/de/` to
`site/locales/<code>/`, set the name in `meta.json` and translate the values. Every language of the web app also gets
pages on the website (in German until it has a site translation), because the demo links to them. The pages of the
device knowledge (`docs/devices/`, #512) stay English; their frame comes from `docs.json` and is translated like the rest.

**Adding a language** needs no code changes:

1. Copy `web/src/locales/de/` to `web/src/locales/<code>/` (e.g. `fr`), set the name in `meta.json`
   (`{"name": "Français", "complete": false}`) and translate the values, keep the keys. The language appears in the
   language switch by itself; `"complete": false` marks it as a preview.
2. Copy `src/openampere/locales/de.json` to `src/openampere/locales/<code>.json` and translate the values.
3. Run `npm run check:i18n` in `web/` and `.venv/bin/pytest tests/test_i18n.py`. Missing texts are allowed, they appear
   in German; the check prints how much is translated.
4. Optionally the website: copy `site/locales/de/` to `site/locales/<code>/` as described above and run
   `node scripts/build-site-pages.mjs`, which lists the texts still missing.

**New texts in the app:** add the German text under a fitting key and, if you can, the English one. A text missing in a
language falls back to German.

## Labels on issues

An issue labelled `waiting for reply` waits for an answer from the reporter or another owner, for example a
diagnostics report or a test with the next version. Maintainers set it when they ask; a workflow removes it as soon as
someone else answers or the issue is closed, so the issue is back with the maintainers.

## Workflow for code contributions

Looking for a first task? Issues labelled
[`good first issue`](https://github.com/Gr33ndev/OpenAmpere/labels/good%20first%20issue) are small and self-contained,
for example a missing test, a text that is hard to understand or a small fix. Comment on the issue and ask if anything
is unclear.

1. Open an issue or comment that you would like to take it on. For larger changes, wait for brief feedback on the
   approach.
2. Fork the repository and create a branch (`fix/…`, `feature/…`, `docs/…`).
3. Make the change, add tests, check locally (see below).
4. Open a pull request using the template, with the title in [commit format](#commits-and-pr-titles), and link the
   issue (`Fixes #123`).
5. Wait for the review and address the comments. Please do not force-push while a review is in progress.

## Code review

Every change goes through a pull request; only the release commit of `scripts/release.sh` (version number and
changelog) is pushed directly to `main`. A maintainer reviews the pull request
on GitHub, comments on the lines in question and approves it or asks for changes. Once there is a second maintainer,
changes to drivers and control functions need a review by someone other than the author (see
[GOVERNANCE.md](GOVERNANCE.md#becoming-a-maintainer)).

The review checks:

- **Purpose:** the change solves the problem from the linked issue and nothing unrelated.
- **Safety:** anything that writes to an inverter follows [Inverters and control](#inverters-and-control): master
  switch and test mode respected, limits checked, value read back, change logged; new registers have a source.
- **Tests:** new logic has tests; a bug fix has a test that fails without the fix.
- **Texts:** texts in the app go through `t()`, are complete German sentences and understandable for non-technical
  users.
- **Privacy:** no personal data and nothing that identifies an installation in code, tests, screenshots or the
  description.
- **Security:** input from the network, files and devices is checked; no secrets in logs or responses.
- **Dependencies and licenses:** no new dependency without agreement in the issue; third-party code only with a
  compatible license and attribution.
- **Documentation:** user guides, `docs/` and the demo are updated in the same pull request.

An automatic review with Claude (`.github/workflows/ai-review.yml`, instructions in
[.github/claude-review.md](.github/claude-review.md)) comments on pull requests from this repository once they are
ready for review, after every push and again on the label `ai-review`. It checks the points above, the issue against the change and
the device knowledge in `docs/devices/`. Its comments are hints, not a decision; it does not replace the review of
a maintainer. Authors (and agents) work through its findings before asking for that review: fix each one that holds,
answer the others with a reason, and wait for the review of the next commit until nothing is open. If the check `review` fails, the review wrote nothing: remove the label `ai-review` and add it again.
Pull requests of the dependency workflow are skipped; the label `ai-review` starts a review for them.

A pull request is accepted when all CI checks pass, every review comment is resolved and a maintainer has approved
it. It is then squash-merged with the PR title as the commit title.

## Development environment

Requirements: Python 3.11+ and Node.js 22.12 or newer. You do not need a real system – the simulator emulates FoxESS and SAJ
devices, including proxy errors and delays. The commands are in the
[README](README.md#development-without-a-real-system).

Before the PR:

```bash
.venv/bin/pytest
```

```bash
.venv/bin/ruff check .
```

```bash
cd web && npm run lint && npm run build
```

UI tests ([Playwright](https://playwright.dev), `web/ui-tests/`) open every page of the built app on a desktop browser
and an iPhone (Safari's engine), with the API answered by the demo simulation. They fail on errors in the browser
console and on broken layout rules: nothing wider than the screen, the bottom navigation stays at the bottom while
scrolling. Once, install the browsers; then run them after `npm run build`:

```bash
cd web && npx playwright install chromium webkit
```

```bash
cd web && npm run test:ui
```

If dependencies change, one command regenerates the lockfiles and the license list (requires
[uv](https://docs.astral.sh/uv/)). The files belong in the same commit; otherwise CI fails until the "Dependency
files" workflow adds them:

```bash
scripts/deps.sh
```

### Tests and coverage

CI measures which lines of the backend the tests run (#630). At least **70 % of the lines a pull request adds or
changes** in `src/openampere/` must be covered; old code is not counted. The `backend` job fails below that and
lists the uncovered lines in its summary. To check locally before pushing:

```bash
.venv/bin/pytest --cov --cov-report=xml
```

```bash
.venv/bin/diff-cover coverage.xml --compare-branch=origin/main --fail-under=70
```

Cover new code with tests rather than lowering the bar. Code that can only run against a real device or the host
(and not against the simulator or a mock) may be excluded with `# pragma: no cover` and a comment saying why.
Code that only runs in a separate process started by a test is not measured and counts as uncovered.

## Code rules

- **Style guides, checked in CI:**
  - **Python:** [PEP 8](https://peps.python.org/pep-0008/) as checked by [ruff](https://docs.astral.sh/ruff/)
    (pycodestyle and pyflakes rules, configured in `pyproject.toml`). Lines are wrapped at about 120 characters; the
    length itself is not enforced, so long messages and tables stay readable.
  - **TypeScript:** TypeScript's strict mode plus the recommended rules of [Biome](https://biomejs.dev)
    (`web/biome.jsonc`, the few rules that are switched off are explained there). Formatting is not enforced.
  - An exception in the code needs a comment at its place that says why (`# noqa: <rule>  (reason)` or
    `// biome-ignore <rule>: <reason>`).
- **Copyright and license in every source file:** the first lines (after a `#!` line or `<!doctype html>`) are, in
  the comment style of the language:
  ```
  SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
  SPDX-License-Identifier: MIT
  ```
  `tests/test_source_headers.py` checks this.
- **Match the surrounding code:** Adapt naming, comment density and style to the code around it. Comments and
  identifiers in English; texts in the app always via `t()` with a key, German first (see
  [Translating the app](#translating-the-app)).
- **Understandable for non-technical users:** The app is aimed at system owners without technical knowledge. No jargon
  without explanation; error messages as complete German sentences with a hint on what to do.
- **Everything configurable in the app:** New options belong in the UI, not only in a configuration file.
- **Always keep the demo up to date:** The demo on the project page is the same web app, only the data comes from a
  simulation in the browser (`web/src/demo/`). New screens appear there automatically. If the app reads a new API
  endpoint, it needs a demo response in `web/src/demo/server.ts` (or an entry marking it as write-only or not needed in
  the demo). `npm run check:demo` checks this, and so does CI.
- **Tests:** New logic gets tests; bug fixes get a test that shows the bug beforehand. Tests using the simulator always
  stop the collector in a `finally` block.
- **Accessibility:** Touch targets at least 44 px, sufficient contrast in light and dark, meaningful `aria` attributes.
- **No new dependencies** without agreeing on them in the issue.

### Inverters and control

Adding support for a new inverter or battery? Read [Writing a driver](docs/writing-a-driver.md) first: it explains
detection, the read and write path, the simulator, the tests a driver needs and how to get it reviewed.

Mistakes when writing can affect devices, the warranty or the grid connection requirements. Therefore, additionally:

- **New registers only with a source:** manufacturer documentation, a project with a compatible license (name the
  source on the device page in `docs/devices/` and in `NOTICE`) or a diagnostics report from a real device.
- **Writing functions** are only reachable via the control features, respect test mode, check limits before writing,
  read back afterwards and write to the log.
- **Continuous control** (e.g. charging based on price) only via remote control with a watchdog, never via
  permanently stored registers. Only a device without such a remote control (SAJ, #377) may use a short time slot
  of the inverter that ends by itself and that OpenAmpere extends.
- **Legal topics** (feed-in limitation, § 14a EnWG, EEG) must be raised in the issue before any code is written.
- **Device knowledge** (a register, a behaviour seen on a device, a confirmation, a correction) goes onto the device
  page in [docs/devices/](docs/devices/README.md) in the same pull request, with its status and source. The README
  there has the rules: not official information, sources in own words, no NDA material, no personal data.
- **Which devices are supported and confirmed** (and what EKD sold) is kept in one file,
  [docs/devices/support.json](docs/devices/support.json) (#526). Change it there and run
  `node scripts/device-support.mjs`: it writes the tables in both READMEs, in `docs/devices.md` and `docs/devices.de.md`
  and in `docs/devices/topics/names.md`, and the website builds its device page and the list on the home page from it.
  Never edit the parts between the `generated:` markers by hand; `npm run check:devices` in `web/` (CI) fails when they are out of date. The evidence
  for a confirmation stays on the device page.

### Adding grid operators (meter readings)

Every grid operator has its own customer portal. To add another grid operator:

1. A module in `src/openampere/gridmeter/` with a class that extends `Provider` from `base.py`: `meters()` returns the
   active meters, `daily()` the kWh per day for consumption (`import`) and feed-in (`export`). Errors as
   `ProviderAuthError` (login rejected, not retried automatically) or `ProviderError` (try again later).
2. Add the class to `PROVIDERS` in `gridmeter/__init__.py` and the key to `meter.provider` in `config.py`.
3. A test with a mocked portal as in `tests/test_gridmeter.py`, without real credentials.
4. Name the source for the endpoints and login in the module docs and in `NOTICE`. Prefer official interfaces.

Storage, fetching every three hours, meter selection and billing are the same for all grid operators.

A meter reader in the home network (like `iometer.py`, #740) is a provider too. It sets `login = "host"` and
overrides `create()` and `ready()` to take the address from `meter.host` instead of a login, sets `every_s` to read
more often, and keeps what it needs between fetches in `self.state` (stored in the database by `GridMeter`). A meter
has no history: such a provider builds the daily values itself from readings around each midnight, and a day it could
not build stays unknown, never 0 (the billing then counts the inverter's value for it).

### Third-party code and trademarks

- **No code, graphics or texts from other apps**, in particular not from the Ampere.IQ app or its decompiled code.
  Only facts are taken over (register addresses, data formats, interfaces).
- Code from other open-source projects only with a compatible license and attribution.
- Use company and product names only descriptively, see the [legal notes](README.md#background--legal-notes).

## Commits and PR titles

We use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). CI checks this.

```
<type>(<scope>): <short description in imperative mood, English, lowercase>
```

Examples: `fix(report): keep daily totals after midnight`, `feat(saj): read battery temperature`,
`docs: explain the VPN setup`.

| Type | Used for |
|---|---|
| `feat` | new feature for users |
| `fix` | bug fix |
| `docs` | documentation only |
| `refactor` | restructuring without changed behavior |
| `perf` | faster or more efficient |
| `test` | tests only |
| `build` | Docker, dependencies, packaging |
| `ci` | GitHub Actions |
| `chore` | maintenance that fits no other category |
| `revert` | reverts a commit |

- **Scope** (optional): e.g. `modbus`, `foxess`, `saj`, `report`, `dashboard`, `ui`, `api`, `auth`, `control`,
  `charging`, `tariffs`, `import`, `diagnostics`, `docker`, `deps`.
- **Breaking changes** (e.g. a changed database or settings that users have to adjust): `!` after the type,
  e.g. `feat(api)!: …`, and a `BREAKING CHANGE: …` paragraph in the body describing the required adjustment.
- Explain the why in the body, not just the what.
- PRs are squash-merged; the **PR title** becomes the commit message and must therefore follow this format as well.
- No links to private chats, tickets or sessions, no personal data and nothing that identifies an installation in
  commits.

## Releases

The maintainer team creates releases from `main`:

```bash
scripts/release.sh 0.2.0
```

```bash
git push origin v0.2.0
```

Wait until the "Release" workflow for the tag has finished successfully, then:

```bash
git push origin main
```

The script sets the version in `pyproject.toml`, `web/package.json`, the Home Assistant integration and the Home
Assistant app (`ha-app/config.yaml`), adds the version to the changelog, commits it and creates a signed tag. The
"Release" workflow then builds the Docker images and creates the GitHub release. `main` comes last because Home
Assistant offers the new app version as soon as `main` has it: the image must exist by then. The
changelog (`web/public/changelog.json`, built by `scripts/changelog.py`) is generated from the commit messages since
the last tag and shown in the app (Mehr → Über OpenAmpere → Changelog), on the website and as the release notes, so
good commit titles pay off: `feat` ends up under "Neu" (New), `fix` under "Behoben" (Fixed).

The commit titles are English. For owners, a version can also get a short summary in plain German (and optionally
English). Write it before running the script, in `changelog/<version>.json`:

```json
{"de": "Kurz gesagt: …", "en": "In short: …"}
```

German is required, English optional, a blank line (`\n\n`) starts a new paragraph, `#123` becomes a link. The file
does not need to be committed: `release.sh` checks it, adds the summary to the version's entry in the changelog and
commits the file with the release. The app shows the summary above the list in the app's language (else German), the
website in the page's language (else German), the GitHub release notes German and then English. A version without a
file has no summary; when the changelog is built again (`scripts/changelog.py rebuild`), summaries already in it are
kept.

## License

By contributing, you agree that your contribution is published under the project's [MIT License](LICENSE).

## How we treat each other

Friendly, factual, patient – many people here are not developers but affected owners who want to keep using their
system. Disparaging comments will be removed.
