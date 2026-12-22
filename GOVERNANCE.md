# Governance

Deutsch: OpenAmpere wird derzeit von einer Person betreut. Ideen, Fehlerberichte und Beiträge sind willkommen, auch auf Deutsch; entschieden wird offen in Issues und Pull Requests.

## Maintainer

OpenAmpere currently has one maintainer: [@Gr33ndev](https://github.com/Gr33ndev). The maintainer reviews and merges pull requests, makes releases and has the final say on what goes into the project.

## Roles and responsibilities

| Role | Who | Responsibilities |
|---|---|---|
| Maintainer | [@Gr33ndev](https://github.com/Gr33ndev) | Triages issues and answers questions; reviews and merges pull requests; makes the final decision; makes releases (signed tags with `scripts/release.sh`) and writes the release summary; keeps the repository settings, the website and the release workflow running; keeps the [roadmap](docs/roadmap.md) current. |
| Security contact | the maintainer | Receives private vulnerability reports and handles them as described in [SECURITY.md](SECURITY.md#how-a-report-is-handled). |
| Contributor | anyone | Reports bugs and ideas, sends device reports, translations and pull requests following [CONTRIBUTING.md](CONTRIBUTING.md). Contributors have no merge or release rights. |

## How decisions are made

- Everything starts as an issue, so the reasons are visible. Bigger changes are agreed on in the issue before a pull request is opened (see [CONTRIBUTING.md](CONTRIBUTING.md)).
- Anything that writes to an inverter is held to a higher standard: it must stay behind the control switch and the test mode, values are checked before writing and read back afterwards, and the registers must be documented or confirmed by a diagnostic report from a real device. When in doubt, a feature stays read-only.
- Users come first: OpenAmpere was started for owners of systems from the insolvent company EKD. The app and the user guides stay German and understandable for non-technical users.

## Account security

Everyone who can change the repository or read private vulnerability reports must use two-factor authentication on
GitHub with an authenticator app (TOTP), a security key or a passkey. SMS alone is not enough.

The update helper of existing installations and the documented `gh attestation verify` commands trust images signed
by the release workflow of `github.com/Gr33ndev/OpenAmpere`, identified by these names only. The account `Gr33ndev` and
the repository `OpenAmpere` must therefore never be renamed, transferred or deleted: a freed name could be registered by
someone else, whose release workflow would then pass the check. A move needs a new release of the update helper first,
and every installation must run the install script again.

The Android app (#567) is trusted through its signing key instead: Android installs an update only when it is signed
with the same key as the installed app. The maintainer holds the key, in the GitHub environment `android-release`
(only for version tags and `main`) and in an offline backup ([docs/android-signing.md](docs/android-signing.md)).
The SHA-256 fingerprint of its certificate is
`26952e8da7f7093cf8ea99622d1576c88d075896b851e8ba4ff792f109854886` (also in `android/signing-certificate.sha256`).
Handing it over, or losing it, decides who can ship updates to tablets; a new maintainer gets it only together with
the right to make releases. The package name is registered with this key through Google's developer verification
(#608), in the maintainer's account in the Android Developer Console: certified Android devices install and update
only registered apps (in a few countries since September 2026, everywhere from 2027). Like the key, the registration has to move to a new maintainer's own verified account before
they make releases; the move goes through Google, with a proof signed by the key.

## If the maintainer is no longer available

OpenAmpere must go on when the maintainer cannot or does not want to continue. The maintainer has named a trusted
person who takes over in that case. This person has access to everything that is needed to answer and close issues,
merge pull requests and make a release within a week:

- the GitHub account `Gr33ndev` with the repository, its settings and the website,
- through this account the release workflow, which signs the Android app with the key in the GitHub environment
  `android-release`. The person needs no copy of the key for a release.

The access data, including what two-factor authentication asks for, is kept outside the repository. The person keeps
the names of the account `Gr33ndev` and the repository `OpenAmpere` unchanged (see
[Account security](#account-security)): a transfer or a new name would break updates of existing installations.

Releases of the Android app go on as before, because every APK signed with the same key counts as registered
([docs/android-signing.md](docs/android-signing.md#google-developer-verification)). The key and the registration move, as
described above, only when a new maintainer makes releases from an account of their own.

Whoever takes over either continues as maintainer or hands the project to a contributor following
[Becoming a maintainer](#becoming-a-maintainer). The source code stays available under the MIT license in any case.

## Becoming a maintainer

People who contribute regularly and carefully, for example drivers, reviews or helping others in issues, can be invited as maintainers. With a second maintainer, changes to drivers and control functions will need a review by someone other than the author.

## Code of Conduct

Everyone in the project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
