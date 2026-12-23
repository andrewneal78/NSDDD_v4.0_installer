# NSDDD 4.0: information for IT departments

This page is for IT and information-security staff asked to approve NSDDD on a university or organisation computer.
NSDDD (the National Security and Defence Documents Dataset) is a research dataset of published national security and
defence strategy documents, with a search app that runs on the user's own computer. It is developed at the University
of Edinburgh. NSDDD 4.0 is a beta pre-release; the final release will be on Edinburgh DataShare in early 2027.

## In brief

| Question | Answer |
|---|---|
| Administrator rights | Not needed. Everything installs in a folder the user owns. One exception, Windows only: if the Microsoft Visual C++ x64 runtime is missing, the installer downloads Microsoft's signed installer from `aka.ms`, checks its Microsoft signature, and Windows asks for administrator approval. |
| What it installs | One folder (wherever the user unpacks it) holding the program, a Python virtual environment (`.venv`) and the data (about 4 GB in total; 10 GB free needed during installation). The Windows package bundles its own Python in the same folder. |
| System changes | None. No services, scheduled tasks, drivers, browser extensions, registry entries, PATH changes or start-up items. The installer only reads the registry, to see whether the VC++ runtime is present. |
| Network listening | The search page (Voilà) listens on `127.0.0.1` only (port 8867, or a free port if that is taken), so other computers cannot reach it. The optional API server and the MCP server for AI assistants also run locally only. |
| Data sent out | One request a day to `nsddd.goatcounter.com` with the app version, data version and OS family (no searches, no personal data, no cookie). It can be turned off (see below). |
| Updates | Program and data updates are **signed** (Ed25519, minisign format) and checked before installation; see [Updates](#updates). |
| Licence | Code and dataset licence: being finalised with Edinburgh Innovations (University of Edinburgh). |
| Contact | See [`SECURITY.md`](SECURITY.md). |

## Network addresses

All connections are outbound HTTPS (port 443). Nothing is received from outside.

| Address | When | Purpose |
|---|---|---|
| `github.com`, `codeload.github.com`, `raw.githubusercontent.com`, `api.github.com` | Install; each start (update check) | Program updates: the `VERSION` file, the tagged release zip, its change list |
| `objects.githubusercontent.com`, `release-assets.githubusercontent.com` | Install; when a data update is published | Data archives (search index, texts, model) from the GitHub release `data-4.0-pre` |
| `pypi.org`, `files.pythonhosted.org` | Install; once after an update that changes package versions | Python packages, at the pinned versions in `constraints.txt` |
| `download.pytorch.org` | Linux only: install, and package updates | CPU-only PyTorch |
| `abetlen.github.io` | Windows and Linux: install only (optional) | Prebuilt runtime for the optional AI cluster headings |
| `aka.ms` (Microsoft) | Windows: install, only if the VC++ runtime is missing | Microsoft Visual C++ x64 runtime |
| `nsddd.goatcounter.com` | At most once a day at start-up | Anonymous start-up count (can be turned off) |

The search model runs locally; NSDDD sends no search, document or text to any AI service. The "Report a problem" link
on the search page opens a Microsoft Forms page (University of Edinburgh) in the user's browser only when clicked,
and nothing is sent until the user presses Submit.

## Settings for managed computers

Set these as user or system environment variables (or with an empty file of the given name next to `launch.py`):

| Setting | Effect |
|---|---|
| `NSDDD_AUTO_UPDATE=0` | No automatic installs of any kind (program, packages, data). Use this to deploy one fixed, tested version. Updates can then be applied deliberately with `python launch.py --update-only`. |
| `NSDDD_NO_PING=1`, or a file `no_ping` | Turns off the anonymous start-up count. |
| `NSDDD_AUTO_DATA_UPDATE=0`, or a file `no_data_update` | New data is announced but not installed. |
| `NSDDD_UPDATE_ASK=0` | Installs program updates without asking when NSDDD runs in a terminal window. |
| `NSDDD_VOILA_TOKEN=1` | For computers that several people log in to: each run uses a private link with a random access token, so other users of the machine cannot open the search page. |
| `NSDDD_LOW_POWER=1` | Two CPU threads; charts and exports off. For low-specification machines. |

## Updates

- **Program updates** come from fixed, tagged releases of the public repository (`v<version>`). Each release contains
  `RELEASE_MANIFEST.json` (the SHA-256 of every file) and a signature made with the editor's release key, which is
  never stored on GitHub. The launcher installs an update only if the signature verifies against a public key built
  into the program and every file matches; otherwise it changes nothing. A second, offline key exists in case the
  first is lost. The public keys are `nsddd_release_key.pub` (minisign key ID `FB85CD8B547DDE5C`) and
  `nsddd_backup_key.pub` (`D50B1CF2B4E544A1`).
- **Data updates** are listed in a signed `data_version.json` with the SHA-256 of every archive. Each archive is checked
  before it is unpacked; a failed or partial update leaves the installed data as it was.
- **Package updates.** When a release pins new versions of Python packages (usually for security fixes), the next start
  installs exactly those versions with pip, into NSDDD's own environment only.
- Program files that a release no longer contains are removed, but only if they are unchanged since the previous signed
  release. User files and the `outputs` folder are never touched.

To check a release by hand: `minisign -Vm RELEASE_MANIFEST.json -p nsddd_release_key.pub`, or
`python3 release_signing.py verify-tree . "$(cat VERSION)"` in the program folder, which also checks every file.

## Windows package

`NSDDD_4.0_Windows.zip` (package 2026.10.13.4, release `v4.0-pre-2026.10.09.1`, 444,978,632 bytes)<br>
SHA-256: `e18f5435542bc20aa100394f8b30b3b34370fbd13c7c605bd73c5a1e42ea0d92`<br>
Signature: `NSDDD_4.0_Windows.zip.minisig` on the same release page (`minisign -Vm NSDDD_4.0_Windows.zip -p nsddd_release_key.pub`).

To check the hash in PowerShell: `Get-FileHash .\NSDDD_4.0_Windows.zip -Algorithm SHA256`.

The package's files are not yet signed with an Authenticode certificate, so Windows SmartScreen may warn the first time
`Setup.bat` runs ("Windows protected your PC": choose *More info*, then *Run anyway*). The package is started with
`Start NSDDD.bat` and uses no VBScript. Windows installs made from the GitHub zip with `install.py` start with `Launch.bat`;
their older `Launch.vbs` still works, but Windows is phasing out VBScript and some organisations block it.

## macOS

The Mac version is a set of scripts run by the user's own Python, not an app bundle, so it is not notarised by Apple.
macOS asks for confirmation the first time `Install NSDDD.command` or `Launch.command` is opened (System Settings >
Privacy & Security > *Open Anyway*), or the user can run `python3 install.py` and `python3 launch.py` in Terminal.

## Software bill of materials and known issues

CycloneDX SBOMs of every pinned package are in `sbom/` (`nsddd-constraints.cdx.json`, and
`nsddd-constraints-intel-mac.cdx.json` for Intel Macs). A GitHub Actions job runs `pip-audit` on every change.

Known, accepted issues (checked 2026-12-23):

- `diskcache` 5.6.3 (PYSEC-2026-2447, no fixed version yet) is used only by the optional AI-headings runtime
  (`llama-cpp-python`), for a cache in the user's own folder.
- `pillow` 13.0.0 (CVE-2026-137940, published 2026-12-22, no fixed version yet): a crafted TIFF can crash a program that
  uses Pillow's `ImageMath` division. NSDDD does not use `ImageMath` and does not open image files; Pillow is installed
  because other packages need it. It will be updated when a fixed version is published.
- **Intel Macs** stay on PyTorch 2.2.2, the last release built for them, and therefore on the matching versions of
  `transformers` and `sentence-transformers`, which have published advisories. The model files NSDDD loads are its own
  (shipped in the signed data release, in safetensors format), not downloaded from third parties. Apple-silicon Macs,
  Windows and Linux use current versions.

## Uninstalling

Delete the NSDDD folder. If the user chose a data folder outside it during installation, delete that too. Nothing
else is left on the computer, apart from the browser's normal history.
