# NSDDD v4.0 — National Security Documents Search

> **Beta pre-release:** NSDDD 4.0 is a beta pre-release. The texts are good for searching but not for quoting: they are still being checked against the source PDFs and cleaned. In December 2026 a separate AI system audited the texts against the page images: 36 of 84 random pages (43%, 95% interval 33–54%) had an error of content, most often text out of place at a page break, column, box or footnote. The errors found are being corrected. **Quote only from the document's PDF:** text can be missing, out of place or wrongly joined, and tables and charts are not reproduced reliably. 242 documents are machine translations and are labelled as such, and 19 documents read by machine from scanned pages are labelled ‘Unverified scan’. The full dataset will be released on Edinburgh DataShare in early 2027, with all the new documents from 2026 plus other additions as they are found; bug fixes are published as updates until then. The installer downloads its data from this project's GitHub release (`data-4.0-pre`), not from DataShare. The DataShare link and citation below refer to 3.5 and will be replaced for the final release. The standalone Windows package ([`NSDDD_4.0_Windows.zip`](https://github.com/andrewneal78/NSDDD_v4.0_installer/releases/download/v4.0-pre-2026.10.09.1/NSDDD_4.0_Windows.zip), about 0.45 GB, on the [Windows release page](https://github.com/andrewneal78/NSDDD_v4.0_installer/releases/tag/v4.0-pre-2026.10.09.1)) is built separately from this repository; its `Setup.bat` downloads the same data during set-up, after which it runs offline. New users should start with `start_here.html`.

Local semantic search across the [National Security and Defence Documents Dataset (NSDDD) v4.0](https://datashare.ed.ac.uk/handle/10283/9182): **851 national security strategy documents from 126 countries, 1987–2026**, with about 1.75 million pre-computed segment embeddings (a segment is a sentence, heading or list item) in English and 40 original languages. You can search in English or in any of those languages, and look up exact terms in the original texts with keyword search.

Search by concept, filter by country, region, organisation, year, and more — entirely offline after installation.

> **User guide:** The NSDDD 4.0 topic-search guide, [NSDDD_Topic_Search_guide_v4.0.pdf](NSDDD_Topic_Search_guide_v4.0.pdf), covers the search settings, keyword and Boolean search, clustering, social-scientific search strategies, and using NSDDD with an AI assistant through the MCP (which offers semantic, keyword and Boolean search).

---

## Requirements

| | Minimum | Recommended |
|---|---|---|
| RAM | 8 GB | 16 GB |
| Free disk space | 10 GB | 15 GB |
| Storage | SSD strongly advised | SSD |
| Processor | Any 64-bit Intel/AMD or Apple Silicon (about 2018 or later) | Apple M-series, or a recent Intel/AMD with 8+ cores |
| Graphics card | Not needed | Not needed |
| Operating system | macOS 12+ (Apple silicon or Intel), x64 Windows 10/11, or 64-bit Linux | |
| Python | 3.11 or 3.12 (64-bit) | 3.12 |

**Why 8 GB of RAM?** The search app itself peaks at about 3 GB: the language model (Qwen3-Embedding-0.6B, about 1.1 GB), the search index (0.6 GB) and working memory. Segment texts are read from disk as needed rather than held in memory. The operating system, the search interface and your browser come on top, so 8 GB is the practical minimum; 16 GB keeps it fast alongside other work. 4 GB computers are not recommended.

**Why 10 GB of disk?** The installed files take about 4 GB (search index 0.6 GB, segment texts 0.4 GB, language model 1.1 GB, document viewer pages 0.5 GB, Python environment 1–2 GB). During installation the downloaded zip files sit alongside the unpacked files, and later data updates need room for a second copy of what they replace. The installer refuses to start with less than 8 GB free.

**Counting passages:** the corpus holds each translated document in English and in its original language, and both can match a search. By default each passage counts once: an original-language match is merged into the English match of the same passage (the English row also carries the original text). The results banner, the export's Search settings sheet and the MCP field `pairs_merged` say how many were merged. Untick *Count each passage once* to count both.

**Speed:** depends on processor, storage and the number of results. The search page loads the data and the encoder when it opens (up to a minute), so every semantic search is fast, the first included. In Low Power mode the encoder loads on the first semantic search instead. Keyword and Boolean searches use SQLite and never need the encoder.

---

## Installation

### Before you start

**Opening a terminal**

You will need to open a terminal (command line) to check your Python version and run the installer.

- **Mac:** Press `Cmd + Space`, type "Terminal", then press Enter. Or open **Applications > Utilities > Terminal**.
- **Windows:** Click the Start menu, type "Terminal" or "Command Prompt", then press Enter.

---

**Do you have Python 3.11 or 3.12?** (On a Mac you can skip this: `Install NSDDD.command` in Step 3 fetches Python itself if needed.)
Most Macs do. Windows often does not. To check, open a terminal (see above) and type:

```
python3 --version
```

If you see `Python 3.11` or `Python 3.12`, you're ready. If not (or if the command isn't found), install Python from https://www.python.org/downloads/ — on Windows, tick **Add Python to PATH** during install.

**Windows note**

Most Windows users should use the standalone Windows package described at the top of this page, which brings its own Python. The steps below are for installing from this repository. This build uses pinned dependencies for Python 3.11/3.12; Python 3.12 is tested. If you need to install Python, choose Python 3.12 from https://www.python.org/downloads/ — tick **Add Python to PATH** during install.

**Linux note**

On Debian and Ubuntu the installer needs the `venv` module, which is a separate package: `sudo apt install python3-venv` (or `python3.12-venv`).

---

### Step 1 — Download the installer

Download the [installer zip](https://github.com/andrewneal78/NSDDD_v4.0_installer/archive/refs/heads/main.zip) (on the GitHub repository page you can instead click the green **Code** button, then **Download ZIP**). Extract the ZIP — GitHub will usually create a folder called `NSDDD_v4.0_installer-main`.

---

### Step 2 — Open a terminal in that folder

Mac users who double-click `Install NSDDD.command` in Step 3 can skip this step. On Linux and Windows, right-click the extracted installer folder and open a terminal there.

- **Mac:** choose **Open in Terminal**, **New Terminal at Folder**, or **New Terminal Tab at Folder**.
- On some Macs, these options appear inside the **Services** submenu.
- **Windows:** choose **Open in Terminal**.
- **If you do not see that option:** open the extracted folder first, then open a terminal in that exact folder before running the installer.

---

### Step 3 — Run the installer

| Platform | Command |
|---|---|
| **Mac** | Double-click **`Install NSDDD.command`** (no terminal or Python needed: if the Mac has no Python 3.11 or 3.12 it fetches a private copy into the hidden folder `.nsddd_python`, after checking the download against its published checksum) |
| **Linux** | `python3 install.py` |
| **Windows** | `python install.py` |

When prompted for the install directory, press Enter to accept the default location, or type a different path and press Enter (`~` means your home folder; a relative path is taken from the installer folder). The installer prints the full path it will use.

**Do not move or rename the installer folder after installation.** The Python environment inside it records its own location; if you need to move it, delete `.venv` and run the installer again.

The installer will walk you through:

- Setting up an isolated Python environment (nothing changed system-wide)
- Downloading the search index and the multilingual language model (Qwen3-Embedding-0.6B) from the project's GitHub data release (about 2.5 GB in total; nothing is downloaded from HuggingFace or Edinburgh DataShare), checking each file against the SHA-256 checksum published with the release
- Installing Python dependencies

**Estimated time: 20–45 minutes** depending on internet speed. Downloads can be interrupted and resumed.

---

### Step 4 — Launch

| Platform | How |
|---|---|
| **Mac** | Double-click `Launch.command` in the installer folder |
| **Windows** | Double-click `Launch.bat` in the installer folder (a window shows progress and stays open while NSDDD runs; close it to stop). `Launch.vbs` still works for existing shortcuts |
| **Terminal (Mac / Linux)** | `python3 launch.py` |
| **Terminal (Windows)** | `python launch.py` |

Your browser opens at `http://localhost:8867`. The search interface loads automatically.

If `Launch.command` (Mac) or `Launch.bat` (Windows) do not work, open a terminal in the installer folder and run `python3 launch.py` (Mac) or `python launch.py` (Windows) instead.

The same applies to `Install NSDDD.command`. If macOS says `"Launch.command" Not Opened` because Apple could not verify it, open **System Settings > Privacy & Security**, scroll to the security message about `Launch.command`, click **Open Anyway**, then run it again. If needed, you can also Control-click `Launch.command`, choose **Open**, then confirm.

> On startup, the launcher checks for installer updates before opening the interface. Every update is checked against the editor's signature before it is installed (see [Updates](#updates)).

> The browser may briefly show "server not found" for a few seconds while Voilà starts.

---

## Cluster headings

Search results are grouped into clusters, numbered by size (Cluster 1 is the largest). Press **Add AI headings** above the results and a small local language model
(Qwen3-0.6B, 4-bit, 522 MB) reads the six most central distinct sentences of each cluster and writes a 2 to 8 word
heading. Headings never name a country or nationality, are never in capitals, and are never repeated within a search;
the rules are listed at the top of `_library/cluster_labeller.py`; a cluster the model cannot name
keeps its number. It runs on your own computer (about 0.1 s per cluster; about 1 GB more memory during a search).

It needs the optional `llama-cpp-python` package and the file `model/label_model/qwen3-0.6b-q4_k_m.gguf`. If either
is missing, the 'Add AI headings' button is switched off and clusters stay numbered. You can also request headings during a search with the checkbox. Heading generation has a time budget; unfinished clusters keep their numbers, and the native model is released afterwards.

## Updates

**New documents and data** are delivered as a *data version* on the `data-4.0-pre` GitHub release. At start-up (and in `--update-only`) the launcher compares it with the installed data and downloads only the zips that changed, checks their SHA-256, and swaps them in only when all are complete; `NSDDD_AUTO_DATA_UPDATE=0` announces without installing, and `--no-data-update` skips the check for one run. The editor publishes a version with `python publish_data_release.py` (see its docstring); the code-side `document_metadata_4.0.csv` and `VERSION` are published in the usual way.

While NSDDD 4.0 is a beta pre-release, bug fixes are published often. A download install (the Windows package, or a Mac install from the GitHub zip) **checks for a newer version every time you start it while online, installs it, and tells you** in the launcher window and in a green box on the search page. When the launcher runs in a terminal window, it first shows what the update changes and asks; if you do not answer within a minute, it installs the update. Offline, it starts the version you have.

**Every update is signed.** Each program release carries `RELEASE_MANIFEST.json` (the SHA-256 of every file) signed with the editor's release key, and is published as a fixed, tagged release (`v<version>`). The launcher installs an update only when the signature verifies and every downloaded file matches the manifest; otherwise it changes nothing and starts the version you have. Data updates work the same way: `data_version.json` lists the SHA-256 of each data zip and is signed (`data_version.json.minisig`). The public keys are in `release_signing.py` and in `nsddd_release_key.pub` / `nsddd_backup_key.pub`, so anyone can check a release with [minisign](https://jedisct1.github.io/minisign/): `minisign -Vm RELEASE_MANIFEST.json -p nsddd_release_key.pub`. See `SECURITY.md` and `FOR_IT_DEPARTMENTS.md`.

```bash
python3 launch.py --update-only   # check and install without starting the search page (Update NSDDD.command on a Mac; Update NSDDD.bat in the Windows package)
python3 launch.py --no-update     # skip the check for a new version and for new data, for one run
```

- **Download/ZIP installs:** compares the local `VERSION` with the one on GitHub; if newer, downloads that tagged release, checks its signature, and overlays it while preserving local data folders (`NSDDD_v4.0_workspace`, `outputs`, `.venv`, `data`, etc.). Program files that a release no longer contains are removed, but only when they are unchanged since the previous signed release. When a release pins new versions of Python packages (for security fixes, for example), the next start installs them once with pip, in the launcher window; if that fails, NSDDD starts with the packages it has and tries again a day later.
- **Git installs (cloned repo):** also update themselves at start-up (a fast-forward `git pull`), but only while no tracked file has local changes and your checkout is not ahead of origin. A checkout with edits only announces the update; run `python3 launch.py --update` to pull it yourself.
- To keep a copy of the search data that you rebuilt yourself from being replaced by a data update, create an empty file called `no_data_update` next to `launch.py`: new data is then announced but never installed (run `python3 launch.py --update-only` to install it when you choose).
- Set `NSDDD_AUTO_UPDATE=0` to stop all automatic installs (program, packages and data), or `NSDDD_AUTO_UPDATE=1` to force them in a git checkout that has local changes. `NSDDD_UPDATE_ASK=0` installs updates without asking in a terminal.
- **Shared computers:** the search page only listens on this computer (`127.0.0.1`), but anyone logged in to the same machine could open it. Set `NSDDD_VOILA_TOKEN=1` to give each run a private link with a random token (the browser opens with it). It is off by default so that bookmarks keep working.

## Anonymous start-up count

So the project can see roughly how many installs are in use, NSDDD sends **one tiny request a day** when it starts, to the project's free [GoatCounter](https://www.goatcounter.com) page. It carries only the app version, the data version and your operating system family (Windows, macOS or Linux). It sends no documents, searches, names, e-mail addresses or file paths, and sets no cookie. As with any web request, GoatCounter receives the IP address and keeps only a one-way hash of it to tell visitors apart. Offline, nothing is sent, and a failure never stops NSDDD starting. A git checkout never sends it.

To switch it off, set `NSDDD_NO_PING=1` in your environment, or create an empty file called `no_ping` next to `launch.py`. The code is in `usage_ping.py`.

## Feedback

The search page has a **Report a problem or suggest a feature** link under its title. It opens a short Microsoft Forms page (University of Edinburgh) in your browser; no sign-in is needed. The form already shows your app version, data version and operating system. NSDDD itself sends nothing: the form is submitted only when you press Submit, and you choose what to write and whether to leave an email address. Please do not include names, passwords or other private information.

## Search Interface

The browser-based interface provides:

**Two search modes:**
- **Semantic search** — AI-powered conceptual matching (finds documents about an idea, not just exact words)
- **Keyword search** — exact words and phrases with `*` and `?` wildcards (not regular expressions), optional Boolean operators (AND, OR, and NOT after AND, as in `cyber AND NOT terrorism`) and fuzzy matching

  How a term is matched (the same in keyword and Boolean search): a word is an exact word, so `security` does not find `cybersecurity`; the words of a phrase must be separated by a space, or with *Smart phrase matching* (the default) a hyphen or slash, so `cyber security` finds `cyber-security` but not `cybersecurity`; `*` (any letters or digits) and `?` (exactly one) stay inside a word, so `cyber*` finds `cybersecurity` and `"cyber security" OR cybersecurity` finds both forms. Word boundaries are Unicode, so a Russian or German stem does not match inside a longer word, and case is ignored. Chinese, Japanese, Korean and Thai text has no word boundaries and is matched as a substring. Tick *Match inside words* (`match_inside_words` for the AI assistant and API) to find a word where it is part of a longer one, so `Sicherheit` also finds `Sicherheitspolitik`; this suits German, Finnish, Dutch and other languages that build compounds, but it is slower and finds accidental hits such as `hrung` inside `Führung`.

**Filters:**
- Country (all 126, individually selectable)
- UN region and subregion
- International organisations (NATO, EU, ASEAN, AU, G7, G20, BRICS, Commonwealth, and more)
- Income group (World Bank classification), democracy status (Freedom House), aid-recipient status (OECD) and V-Dem democracy measures, all taken **for the year each document was published**. A document later than a source's last year uses that last year (income 2024, V-Dem 2025); a document earlier than a source starts (aid status before 1996) has no value there
- V-Dem: the Regimes of the World category (closed or electoral autocracy, electoral or liberal democracy) and ranges on any of V-Dem's 128 aggregated measures (for example, electoral democracy index from 0 to 0.3)
- Document numbers: search only the documents you list (`431, 138`, or a range such as `100-110`). The **document catalogue** linked at the top of the search page lists every document with its number, and offers the full metadata file as a download
- Document type (national security strategy, defence white paper, strategic review)
- Year range (1987–2026)
- Most recent year per country only (every document a country published in its latest year)

**Output:**
- Results grouped into numbered semantic clusters, with optional AI-written headings
- Export to Excel (`.xlsx`, the default) or CSV
- Visualisations: results by year, top countries, cluster overview

---

## Dataset

| | |
|---|---|
| Documents | 851 |
| Countries | 126 |
| Coverage | 1987–2026 |
| Segments | about 1.75 million (sentences, headings and list items; some are parts of a sentence): English for every document, plus the original-language text of all 244 translated documents (242 machine translations and 2 official translations) and of 33 documents published in both an official English and a native edition |
| Embedding model | `Qwen/Qwen3-Embedding-0.6B` (multilingual; 256 dimensions, float16; chosen in a 2026 comparison of eight models) |
| Languages | English + translations for 80+ countries |
| DataShare | https://datashare.ed.ac.uk/handle/10283/9182 |

Document types included: national security strategies (NSS), defence white papers (WP), Defence Documents (DD), and Threat Assessments (TA).

---

## Advanced Use

For scripting, custom analysis, or direct access to the notebook:

```bash
jupyter notebook document_metadata_search_voila.ipynb
```

This is the same interface without the browser launcher. Use it if you want to modify the search logic, access results programmatically, or integrate with other notebooks.

To verify your installation or diagnose issues, run:

```bash
python3 verify_install.py      # Windows: python verify_install.py
```

---

### Democracy data sources

Freedom House status comes from *Freedom in the World* (a status history from 1987, to the 2026 edition). V-Dem measures come from the **V-Dem Dataset v16**, Country-Year (Coppedge, Michael, et al. 2026. *V-Dem [Country-Year/Country-Date] Dataset v16*. Varieties of Democracy (V-Dem) Project. https://doi.org/10.23696/vdemds26), published under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). `metadata/Vdem.csv` holds the 118 aggregated V-Dem indices (every measure whose name starts `v2x`) plus the lower and upper bounds of the five headline democracy indices, for 1945 to 2025; V-Dem's roughly 4,300 individual expert-coded indicators are not included (join them from V-Dem by country and year). `Vdem.csv` is shared under the same CC BY-SA 4.0 licence. V-Dem has no data for Aruba, Belize, Bermuda, Brunei, the Cook Islands, French Guiana, Greenland, Niue, Palau, Samoa or St Kitts and Nevis; Serbia and Montenegro (2003 to 2006) uses V-Dem's Serbia series. Freedom House does not rate the six territories among these.

## Citation

The following is the existing NSDDD 3.5 citation, pending publication of the 4.0 record:

> Neal, A. W., & Gardner, R. B. (2026). *National Security and Defence Documents Dataset (1987–2025) v3.5*. University of Edinburgh. Edinburgh DataShare. https://datashare.ed.ac.uk/handle/10283/9182

```bibtex
@dataset{neal_gardner_2026_nsddd_v3.5,
  author      = {Neal, Andrew W. and Gardner, Roy B.},
  title       = {National Security and Defence Documents Dataset (1987--2025) v3.5},
  year        = {2026},
  publisher   = {Edinburgh DataShare},
  institution = {University of Edinburgh},
  url         = {https://datashare.ed.ac.uk/handle/10283/9182}
}
```

---

## Troubleshooting

**`python3` not found**
Install Python 3.11 or 3.12 from https://www.python.org/downloads/ (tick "Add to PATH" on Windows).

**Windows semantic search says the encoder is not loaded**
This is usually an environment problem. Delete the local `.venv` folder and run `python install.py` again. If the problem persists, use 64-bit Python 3.11 or 3.12. Python 3.12 is tested.

**Windows says it cannot open `install.py`**
This usually means Terminal or Command Prompt was opened in the wrong folder, often `C:\Windows\System32`. The easiest fix is to close that window, go back to the extracted installer folder, right-click that folder, choose **Open in Terminal**, then run:

```bat
python install.py
```

If the extracted ZIP created a nested folder with the same name, open the inner folder that actually contains `install.py`.

**`permission denied` after dragging the folder into Terminal (Mac)**
This usually means the folder path was pasted on its own, so Terminal tried to run the folder as a program. The easiest fix is to right-click the extracted folder and choose **Open in Terminal**. If needed, use:

```bash
cd /path/to/NSDDD_v4.0_installer-main
```

or type `cd ` first, then drag the folder in and press Enter.

**`"Launch.command" Not Opened` on Mac**
This is usually macOS Gatekeeper blocking a file downloaded from the internet. To allow it:

1. Try opening `Launch.command` once.
2. Open **System Settings > Privacy & Security**.
3. Scroll down to the message saying `Launch.command` was blocked.
4. Click **Open Anyway**.
5. Run `Launch.command` again.

If that still does not work, Control-click `Launch.command`, choose **Open**, then confirm.

**Loading message doesn't clear / interface doesn't appear**
Wait briefly after launch. The server can take a few seconds to start. If needed, close the tab, wait 10 seconds, and reopen `http://localhost:8867`.

**Multiple browser tabs open / interface freezes**
Each launch starts a fresh server; old sessions are stopped automatically. If you experience freezing, close all browser tabs, wait 10 seconds, and reopen `http://localhost:8867`.

**FileNotFoundError during installation**
Check your internet connection. Re-run the installer command for your platform — downloads resume automatically.

**Memory error when loading**
Close other applications. 8 GB of RAM is the minimum; 16 GB is recommended for comfortable use.

**Other issues**
Open an issue at https://github.com/andrewneal78/NSDDD_v4.0_installer/issues or email andrew.neal@ed.ac.uk

---

## License

The installer code (this repository) is released under the **MIT License**.
The NSDDD dataset is released under **CC-BY 4.0**.
The documents were issued by governments, ministries and other public bodies. Their copyright status depends on the issuing country and has not been checked document by document. Some source PDFs are copies from other sites, such as prints of a web page or compilations made by a third party without official status; check the document's PDF and its source link before citing it as the official edition.

## Lower resource use

Run `python launch.py --low-power` (use `python3` on macOS/Linux), or set `NSDDD_LOW_POWER=1` before launching. Set this during source installation to omit the optional AI-heading download/runtime too. This uses two CPU threads and starts with charts and automatic exports switched off. Tick the desired chart/export options and press **Update charts and exports** to generate them for existing results without another search.

The encoder loads when the page opens (in Low Power mode, on the first semantic search). Keyword/Boolean search needs substantially less memory, so Low Power mode suits computers that mostly use it. Keep one browser search session open: each additional Voilà session has its own kernel and can load another model. The optional MCP server preloads its encoder because loading it inside a Windows tool worker previously hung; running MCP and Voilà together also consumes additional memory.

Search scores, thresholds and hits are unchanged by low-power mode. Searches above 6,000 results (3,000 in low-power mode) skip Ward clustering to avoid quadratic memory growth; all hits remain in the results and exports. `NSDDD_CLUSTER_LIMIT` overrides that limit; increasing it requires more RAM. `NSDDD_THREADS` sets a positive processor thread count. Broad searches can still take time to read and export all their results.

Core dependencies are pinned in `requirements.txt`, with transitive release versions in `constraints.txt`. MCP and the HTTP API are optional: install `requirements-mcp.txt` or `requirements-api.txt` only when using those integrations. AI headings use the optional runtime and GGUF model; their absence does not prevent installation. Fuzzy keyword matching uses `rapidfuzz` (installed with the app); it is switched off if that package is missing.

Setup generates missing document viewers from the installed texts, validates index sizes, every SQLite row mapping and metadata IDs, then runs real keyword and semantic searches before announcing success. `python verify_install.py --keyword-only` checks installations that deliberately omit the semantic encoder. Windows setup includes the Microsoft VC++ x64 redistributable and may request administrator consent or a reboot.

The main test host is Apple silicon macOS with Python 3.12; the offline Windows wheel set targets x64 Python 3.12 and was tested on a Windows 11 laptop and in a Windows 11 ARM virtual machine (x64 emulation) on an Apple M4 Max. **Intel Macs** get PyTorch 2.2.2 automatically (PyTorch 2.9 has no Intel-Mac build); in a test on an emulated Intel Mac the same search returned the identical 566 results and 8 clusters as on Apple silicon, with scores within 0.002. AI headings are not available on Intel Macs. Windows on ARM and 32-bit systems are not supported (PyTorch has no build for them at this version). If port 8867 is occupied, the launcher chooses another free port and prints the actual address. Export links use that address and require the corresponding server to remain running.
