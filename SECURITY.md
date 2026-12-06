# Security policy

NSDDD 4.0 is a beta pre-release maintained by its editor at the University of Edinburgh. The search app runs entirely on
your own computer. This page explains how to report a problem and how releases are protected. IT departments should also
read [`FOR_IT_DEPARTMENTS.md`](FOR_IT_DEPARTMENTS.md).

## Reporting a vulnerability

Please report security problems privately, not in a public issue:

- Use **GitHub's private vulnerability reporting** on this repository (the *Security* tab, then *Report a vulnerability*), or
- use the project's [feedback form](https://forms.cloud.microsoft/Pages/ResponsePage.aspx?id=sAafLmkWiUWHiRCgaTTcYe6os8tOy5JDo0yn0iTzDApUNFhEOTZGM0w1U0dYVDcyM0JOS0NJSkpaUC4u)
  (only the editor sees the answers). Leave an email address if you want a reply.

Say which version you have (shown under the title of the search page, and in the `VERSION` file) and how to reproduce
the problem. You should get an answer within two weeks. Fixes are released as signed updates, which installed copies
pick up the next time they start.

## Supported versions

Only the latest release is supported. Installed copies update themselves at start-up, so most users are on it.

| Version | Supported |
|---|---|
| Latest 4.0 pre-release (`VERSION` on the `main` branch) | Yes |
| Older 4.0 pre-releases | No: start NSDDD while online to update |
| 3.5 and earlier | No |

## How releases are protected

- **Signed program updates.** Each release includes `RELEASE_MANIFEST.json`, which lists the SHA-256 of every file, and
  `RELEASE_MANIFEST.json.minisig`, an Ed25519 signature in [minisign](https://jedisct1.github.io/minisign/) format made
  with the editor's release key. Each release is also tagged `v<version>`. The launcher downloads the tagged release and
  installs it only if the signature verifies against a public key built into the program and every file matches the
  manifest, with none missing and none added. If the check fails, nothing is changed. Someone who took over the GitHub
  account or tampered with a download therefore could not push code to users without the signing key, which is never
  stored on GitHub.
- **Signed data updates.** `data_version.json` on the data release lists the SHA-256 of every data archive and is signed
  in the same way (`data_version.json.minisig`). Each archive is checked against it before it is unpacked, and archive
  paths cannot escape the data folder.
- **Two keys.** The working release key is backed up by a second key kept offline, so a lost key does not strand
  installed copies. Both public keys are in `release_signing.py`, `nsddd_release_key.pub` and `nsddd_backup_key.pub`.
- **Pinned dependencies.** `requirements.txt` and `constraints.txt` pin every Python package to a tested version. A
  GitHub Actions job runs `pip-audit` against the pins on every change, and pins with known vulnerabilities are upgraded
  and re-tested. When a release changes the pins, installed copies install the new versions once at their next start.
- **Local only.** The search page (Voilà) and the optional API listen only on `127.0.0.1`. Only an allow-list of files
  (viewer pages, your own exports and the user guide) can be fetched through the page.

## Checking a release yourself

```bash
# with minisign installed (brew install minisign, apt install minisign, or the Windows binary from its website)
minisign -Vm RELEASE_MANIFEST.json -p nsddd_release_key.pub
# or with the program's own checker, which also checks every file against the manifest
python3 release_signing.py verify-tree . "$(cat VERSION)"
```

The Windows package (`NSDDD_4.0_Windows.zip`) is listed with its SHA-256 on `start_here.html` and in
`FOR_IT_DEPARTMENTS.md`. Its signature, `NSDDD_4.0_Windows.zip.minisig`, is on the same release page.
