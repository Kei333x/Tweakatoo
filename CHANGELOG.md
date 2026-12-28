# Changelog

All notable changes to this project are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [3.2.1] - 2026-12-28

To update from 3.2.0: close Tweakatoo and run the new installer. The program itself has not changed.

### Added
- Installer: an icon on the desktop, with a box on the last page to leave it out. Uninstalling removes it.

## [3.2.0] - 2026-12-28

To update from 3.1.0: download the new files over the old ones and keep the `data` folder, or switch to the installer and copy `data` and `crash_reports` to `%LOCALAPPDATA%\Tweakatoo`.

### Added
- Installer (`Tweakatoo-<version>-setup.exe`), in English and Italian: no Python needed. It installs in `Program Files`, where other programs cannot change the files, adds **Tweakatoo** and **Tweakatoo (administrator)** to the Start menu and can be removed from Windows Settings. Journal, settings and reports are kept in `%LOCALAPPDATA%\Tweakatoo` and survive updates and removal.
- `Tweakatoo-<version>-no-install.zip`: the same program in a folder, to run without installing it.
- `build_app.py`: creates both. The licenses of the included software are in `THIRD-PARTY-NOTICES.txt`.

### Security
- Environment variables that make OpenSSL or .NET load additional DLLs are ignored: any program of the user can set them, and with the monitor running as administrator its DLL would have had those rights too.

### Changed
- The message about a damaged Journal shows the full path of the file that was set aside.

## [3.1.0] - 2026-12-28

To update from 3.0.0: download the new files over the old ones and keep the `data` folder.

### Added
- Italian interface: a language menu at the top right of the page, also reachable from Find (`Ctrl+K`). It covers the page, the notification-area icon, the confirmation dialogs and the entries already in the Journal. English stays the default.
- `languages\it.json`: all the translations in one file, with tests that fail when a text has no translation. How to add a language is explained in the README.

### Changed
- The report language of Crash Analyzer starts from the language of the interface until you choose another one.

## [3.0.0] - 2026-12-28

To update: download the new files over the old ones, keep the `data` folder and run `python -m pip install --user -r requirements.txt` again.

### Added
- `SECURITY.md`: how to report a vulnerability privately.
- Dashboard: a headline in every tab with what matters now; a "Can I close it?" column in the process list, with suspicious programs always at the top; Find (`Ctrl+K`) for tabs, programs and the network test; the list of changes made from the dashboard, with Undo, in the Optimization tab.
- `BRAND.md`: the name and the mascot are not covered by the MIT license. License of the title font in `docs\OFL-MerriweatherSans.txt`.
- MIT license (`LICENSE`); the files created by `build_standalone.py` contain its text and `dist\README.txt` warns that the report contains PC data. A table of dependency licenses in the README.
- `dist\CrashAnalyzer-Quick-EN.bat`, created by `build_standalone.py` together with `CrashAnalyzer.bat`: a portable version that starts without a menu, runs the quick analysis and writes the report in English.
- README: the `--tray` option among the terminal commands.
- Automated tests for every Python module, the page and Crash Analyzer: pytest in `tests\`, Pester in `tests\ps\`.

### Security
- Crash Analyzer: the debugger folder, the system drive and the computer name no longer come from environment variables, which any program of the user can change; as administrator, a planted debugger could have been started.
- If port 8765 is taken by a program that is not the monitor, a message says so; before, the browser opened whatever was there.
- `requirements.txt`: Pillow 12.3 or later. The older versions it accepted have known vulnerabilities, in functions the dashboard does not use.
- Session key: every API request must carry a key created at each start and written only in the dashboard page. Icons and report files use a separate, weaker key. The page receives the key only if it is opened by a program of the same Windows user, not by other users, containers or virtual machines. When the monitor runs as administrator, it takes a single-use address opened by the monitor or by its icon, and each change is also confirmed in a Windows dialog that shows what will be done.
- `Host` and `Origin` are now checked on every request, reads included: a website could read processes and the Journal through DNS rebinding.
- The page can no longer be embedded in other sites and has a Content Security Policy; `REPORT.html` is opened isolated from the dashboard.
- Optimization: the page only says which proposal to apply, settings and values are decided by the server. Apply and undo accept only a closed list of registry values, services and options. An undo that turns off UAC, the firewall or Defender, or turns on Remote Desktop or SMB1, asks for a separate confirmation, because the Journal file could have been modified.
- Ending a process: the server checks that the PID still belongs to the same process and refuses the ones critical for Windows.
- Scripts run with administrator rights are verified before they start (SHA-256 fingerprint in the command line) and their output never overwrites an existing file. PowerShell loads commands only from Windows folders: a module placed in the user's Documents could run with administrator rights. `crash_analyzer.ps1` and `index.html` are read once at startup. The compaction of the Docker disk no longer uses a script file with a fixed name.
- Deletions with administrator rights check each file after opening it and delete that very file: replacing a folder with a junction or a symbolic link, even during the deletion, no longer has any effect. Protected folders are deleted without changing their owner and permissions.
- Crash Analyzer, also in the single-file version, creates the report in a folder that other programs cannot change and copies it to its destination without administrator rights. WinDbg no longer loads extensions from the user's profile. With the monitor running as administrator, the Journal, the settings and the benchmarks are written, and temporary files deleted, without those rights too.
- With the monitor running as administrator, the browser and the apps reopened by game mode start without those rights, and the cleanups of development tools and Docker and the deletion of large files and leftovers are not available.
- Game mode accepts only program names without wildcards and reopens only the programs it closed. The "Open" button opens only Windows pages. Windows tools are started with their full path.
- Undoing a change to UAC or Remote Desktop always asks for a separate confirmation: an edited Journal file could skip it. Undoing the firewall, Defender or SMB1 fixes only turns off what was really off before.
- With the monitor running as administrator, the confirmation dialog can no longer hide part of what will run, shows permanent deletions and everything game mode closes, and the request is refused if it changes while the dialog is open. Undoing power, network adapter, WSL and service changes shows the values that will be written.
- Cleanup: with `%TEMP%` set to a whole drive or to the user's folder, "User temporary files" would have emptied it: that setting is now ignored. The Docker cleanup refuses to work when Docker is connected to another computer.
- A process with a system name that runs from a folder that only looks like `System32` is now reported.
- Only one monitor can listen on the port; malformed or oversized requests are refused.

### Changed
- **The project is now called Tweakatoo** (formerly PC-control), with a new look and a white cockatoo as its mascot, also in the notification-area icon. Data, settings, automatic startup and the `C:\Program Files\PC-control-work` folder keep their names, so nothing has to be set up again.
- Dashboard: the dark theme is now the default, whatever Windows uses; a button switches to the light one and the choice is remembered. The live numbers are in a column on the left. The usage bars inside the process list are gone.
- One change or undo at a time, and scripts with administrator rights have a time limit.
- The Journal keeps up to 5000 entries: notes and changes that can still be undone are never dropped.
- "Left unused": only files in the real temporary folders of Windows can be deleted; a folder just called `Temp` and generic `.tmp` files are only shown. Interrupted browser downloads are offered after 7 days instead of one; torrent and aria2 downloads, which can be resumed, are never offered. A `.dmp` file is offered only if it really is a crash dump.
- Crash Analyzer: chkdsk, DISM and SFC have time limits and are marked "not run" without administrator rights, instead of "errors found". The report lists what could not be read and says when it was made without administrator rights. `-Days` accepts up to 3650.
- Dashboard: nothing is requested while the page is hidden, sections that are not visible are not redrawn, and a notice appears when the data may be out of date.
- Crash Analyzer: run as administrator, it keeps the debug symbols for WinDbg in `C:\Program Files\PC-control-work\symbols` instead of `C:\symbols`; Crash Analyzer no longer uses the old folder. New `-WorkDir` parameter, used by the dashboard.
- API (incompatible with earlier scripts): every request needs the session key. `POST /api/actions/run` takes `{"uids":[…]}` and `POST /api/kill` takes `{"pid":…,"name":…,"started":…}`.
- The whole project is now in English: interface, messages, documentation and code comments. The launchers are renamed to `Start Monitor.bat` and `Start as administrator.bat` (formerly `Avvia Monitor.bat` and `Avvia come amministratore.bat`). Crash Analyzer reports stay available in Italian and English; entries already in the Journal keep the language they were written in.
- README reorganized for visitors from the public repository: summary, quick start, contents, a new "Privacy and security" section (what goes out to the internet, data contained in Crash Analyzer reports, known limits of the local server), "Contributing" and "License" sections.
- Crash Analyzer: the default report language is now English (it used to follow the Windows language), from the command line and `CrashAnalyzer.bat` as well as in the dashboard and the `/api/health/run` API. Italian is still available with `-Lang it`, the `L` key or the "Report language" menu.
- Crash Analyzer is now version 2.1.0.
- ROADMAP: added the technical improvements that emerged from the review.

### Fixed
- Crash Analyzer: the ZIP no longer contains the full output of `systeminfo`, which includes the registered owner, the Windows product ID and the network addresses. If you shared a ZIP made by an earlier version, it is in there (`data\systeminfo.txt`).
- Crash Analyzer: WinDbg is installed only after an explicit "Y" or with the `-WinDbg install` parameter; before, pressing Enter or an environment variable was enough.
- The size of the caches is measured when the Cleanup tab is opened, no longer at every start: with large caches it took tens of seconds of CPU.
- DNS test: only international names are looked up.
- Dashboard: no sideways scrolling in windows down to 360 pixels wide.
- Reading the processes used about one CPU core all the time on PCs with many processes: one reading took over 10 seconds of CPU with 800 processes, now less than 0.1.
- A process that reuses the PID of an ended one no longer shows the name, path and usage of the old one. If the processes cannot be read, the dashboard says so instead of showing old data.
- A change that fails halfway, times out or is interrupted can now be undone from the Journal. Undo restores the original registry type, the power plan that was changed and the default power mode, and reports what it could not restore.
- Undoing `.wslconfig` no longer deletes edits made afterwards.
- Game mode writes down each app before closing it, so it can reopen them even after an interruption, and reports the real result for Docker and WSL.
- "Exit" and `Ctrl+C` wait for a change in progress, so it is always recorded. The dashboard stays available if the notification-area icon fails.
- Large files: an item that changed after the search is no longer deleted, and one that no longer fits in the Recycle Bin is refused instead of being destroyed. Files moved to the Recycle Bin no longer count as freed space.
- Cleanup: the age of temporary files is checked file by file, so recent files inside old folders stay. Failures of DISM, Docker, the Recycle Bin and disk compaction are reported. The Windows Update cleanup puts the services back as they were.
- PC check-up: what could not be read is shown as such, not as fine or as a problem. A third-party antivirus that is off or expired is no longer shown as fine. Fewer false "missing program" warnings. A failed check-up is not restarted in a loop.
- Crash Analyzer: the PCIe, WHEA and WinDbg sections appear in the dashboard with a single row too, also in reports already saved. Stop codes such as `0xC000021A` no longer abort the analysis. An event log that cannot be read is tried again.
- Crash Analyzer: stopping a full analysis also closes its programs and removes the disk test file; a second analysis cannot start while the first is stopping. `CrashAnalyzer.bat` works with the Server service turned off and keeps its parameters.
- Sentinel: a blue screen is counted and notified once, not twice.
- Dashboard: usable from the keyboard (process list, headers, tabs, details, dialogs), with better contrast and status announcements for screen readers. Confirmations start on "Cancel" and close with Esc, a double click no longer sends a change twice, and server errors are shown.
- Benchmark: a failed disk test reports an error instead of impossible speeds; results are saved atomically.
- Network test: a single lost packet no longer means "unstable"; blocked pings and IPv6-only connections get the right message. GPU usage no longer drops to zero every 30 seconds.
- Journal: if `data\journal.json` cannot be read it is no longer treated as empty and overwritten, which erased every entry and its undo. A file locked for a moment is read again, a damaged one is set aside as `journal.corrupt-<date>.json` and reported in the Journal tab, and while the Journal cannot be read or written the Optimization tab and automatic startup change nothing. Entries are now flushed to disk before the old file is replaced.
- Sentinel: if the Windows event log cannot be read, the dashboard and the notification-area icon say so instead of showing "no critical errors". The last valid counts are kept and old events are not notified again.
- Crash Analyzer: an event log that cannot be read is now reported as a high-severity finding, instead of "No unexpected shutdowns logged".
- Crash Analyzer: the online search link for scheduled shutdowns and restarts (event 1074) no longer contains the computer name, which ended up in the Google search.
- Cleanup: the size of items no longer follows junctions and symbolic links. The "Unused pnpm packages" showed tens of GB because the pnpm store contains links to project folders, which were counted in full.
- Cleanup: the "uv cache" considers the folder given by `UV_CACHE_DIR` in addition to the default one in `AppData\Local\uv\cache`, which stays orphaned when the cache is moved; before, one folder was measured and another one was emptied.
- Cleanup: an emptying command that fails (npm, pip, uv, Yarn, pnpm, NuGet) is now marked as failed, in the summary and in the Journal; before, it was reported as successful with the error message next to it. If the uv cache is in use, the warning now arrives after 15 seconds instead of 5 minutes and tells you to close the program started with uv or uvx.
- README: the instructions for quitting the monitor said to end it from the dashboard, which refuses to close its own server; they now point to the icon's "Exit" item and `Ctrl+C`.

## [2.1.0] - 2026-11-06

### Added
- **Large files** (the largest files on disk) in the Cleanup tab (`bigfiles.py`): on-request search across all fixed disks (threshold 500 MB / 1 GB / 5 GB, progress, stop), results grouped by category (video and audio, games, disk images and VMs, archives and installers, development and AI models, programs, backups, dumps and logs, system files, other) with opening in File Explorer and an explanation of the system files (`pagefile.sys`, `hiberfil.sys`, `swapfile.sys`, `MEMORY.DMP`).
  - **"Left unused"** group: old temporary files, interrupted downloads, old `.tmp` files and dumps, `Windows.old`, `$WINDOWS.~BT`, `$Windows.~WS`, `ESD`, extracted drivers; deletion only with an explicit choice and confirmation, a check that the file is not in use, Recycle Bin when possible, UAC for protected folders, a Journal entry with the space freed. The server only accepts paths from the last search.
  - Folders already covered by guided cleanup (temporary files, dumps, Windows Update, Docker) point to the corresponding item.
- API `GET /api/bigfiles`, `POST /api/bigfiles/scan`, `/cancel`, `/reveal`, `/delete`.

### Fixed (pre-release review)
- If moving a file to the Recycle Bin failed, the file was deleted permanently without asking: the operation now stops and offers to retry with "Delete permanently".
- Leftover folders (`Windows.old`, `ESD`, `NVIDIA`, `AMD`, `Intel`...) are searched only on the system disk: on another disk a folder with the same name may belong to the user. Folders that are junctions are ignored.
- The size of `Windows.old` now includes its `WinSxS` too (previously skipped, so the folder looked much smaller).
- An unexpected error during the search no longer leaves it "in progress" forever: the error appears in the status line.
- Interface: during the search the list is no longer redrawn every 1.5 seconds (only the progress updates) and nothing can be deleted; if the server does not respond during a deletion the page no longer hangs; the selected threshold shows the one from the last search.

## [2.0.0] - 2026-10-15

The monitor becomes a complete tool: besides observing, it checks the PC's configuration and fixes it in a reversible way.

### Added
- **"Optimization" tab** (PC check-up) (`audit.py`, `actions.py`): read-only check of power, startup, system, network, privacy, security, drivers and BIOS, valid for desktops and laptops, with status, explanation and buttons to fix.
  - Available changes: Balanced + Best performance plan, sleep, disks, USB, PCIe, Wi-Fi, Fast Startup, startup programs (a switch for each), orphaned entries, SysMain, Windows Search, automatic dump, `.wslconfig`, Game Mode, network adapter power saving, encrypted DNS, telemetry, ads and suggestions, activity history, firewall, Defender, UAC, Remote Desktop, SMB1.
  - Every change reads and saves the previous value; those that need administrator rights go through **a single UAC prompt** per group (`runner.py`).
  - "Apply recommended": a list with the recommended items preselected.
- **"Cleanup" tab** (guided cleanup) (`cleanup.py`): sizes and emptying of temporary files, dumps, error reports, Windows Update downloads, DISM components, Recycle Bin, npm/pip/uv/Yarn/pnpm/NuGet caches, Docker (images, cache and virtual disk compaction), NVIDIA/AMD/DirectX shaders, Spotify, Discord; check of the programs to close first.
- **"Tools" tab**:
  - **game mode** (`gamemode.py`): closes the chosen apps, Docker Desktop and WSL and reopens them when you finish;
  - **benchmark** (`bench.py`): CPU, memory, disk (sequential and 4K latency), network and DNS, with a comparison between two runs and a warning if the PC was busy; during the measurement the monitor pauses process collection;
  - **automatic startup** of the monitor at Windows sign-in.
- **"Journal" tab** (`journal.py`): all changes with date, previous value and outcome, **undo**, manual notes.
- **History of critical events** in the System health tab: bars per day and category over 30/90/180 days, markers for Journal changes and notes, details on hover, table view.
- **Notification-area icon** (`tray.py`, `--tray` option): opens the dashboard, shows the sentinel status, **Windows notification** at every new critical event; `Start Monitor.bat` and `Start as administrator.bat` use it.
- `pystray` dependency (optional: without it, the monitor works without the icon).

### Changed
- `POST` requests now also check the Host header, besides Origin (DNS rebinding protection), because they can now change the system.
- The sentinel notifies listeners (icon) of new events and computes the history per day.

## [1.3.0] - 2026-10-15

### Added
- **Integrated Crash Analyzer** (`crash_analyzer.ps1`, version 2.0.0, derived from the `CrashAnalyzer.bat` 1.x script):
  - **bilingual Italian/English**: `-Lang` parameter, `L` choice in the menu, Windows language as the default;
  - command-line parameters and environment variables (`-Mode`, `-Days`, `-OutDir`, `-Json`, `-StatusFile`, `-WinDbg`, `-NoOpen`, `-NoZip`);
  - **`report.json`** output and a progress file for the dashboard.
- New Crash Analyzer checks, valid for any configuration:
  - **WHEA errors decoded per device**: PCIe port, attached device and error type (receiver, TLP/DLLP, retransmissions...);
  - **PCIe link of graphics cards** from any vendor (lanes and generation), with `nvidia-smi` also the slot maximum and the limit set in the BIOS;
  - **RAM beyond the platform specification** (DDR4 and DDR5, Intel 10th-14th generation and Core Ultra, AMD AM4/7000/8000/9000), more serious if there are already memory crashes;
  - **microcode of 13th/14th generation Intel CPUs** (Vmin Shift);
  - Insider builds, pending restart, graphics drivers older than a year, laptop battery wear, multiple RGB programs active together.
- **"System health" tab** in the dashboard (`health.py`):
  - sentinel without administrator rights, updated every minute, with an indicator in the header and a counter on the tab;
  - starting the quick or full analysis with a UAC prompt, step-by-step progress, stop;
  - report view: main hypothesis, findings with what to do, PCIe, WHEA, WinDbg, tests, filterable events; opening the HTML report, the text version and the ZIP;
  - list of the reports saved in `crash_reports\`.
- `CrashAnalyzer.bat` in the project folder and `build_standalone.py`, which creates `dist\CrashAnalyzer.bat` (a single file to use on other PCs) with a bilingual `dist\README.txt`.
- Endpoints `/api/health`, `/api/health/report`, `/api/health/file`, `/api/health/run`, `/api/health/cancel`, `/api/health/open`.

### Changed
- CPU throttling by the firmware (event 37, written once per thread) is grouped into **episodes**: severity depends on duration and frequency, and "high" only for real thermal throttling.
- Disk errors have severity based on type: bad blocks and predicted failures are serious, an isolated controller reset is informational only.
- The main hypothesis also considers PCIe errors + graphics driver problems, and a single blue screen is no longer described as "recurring".
- The XMP check no longer covers DDR4 only.
- WinDbg is no longer installed automatically in non-interactive runs: `-WinDbg install` is required.
- The disk test starts only with more than 20 GB free (previously 8).

### Fixed
- With a `PSModulePath` inherited from PowerShell 7, Windows PowerShell 5.1 could fail to load the Storage and PnpDevice modules.

## [1.2.0] - 2026-10-15

### Added
- **Network panel** in the summary: live download and upload speed, adapter name and link speed (`network.py`).
- **Network test on request**, from the button in the Network panel or with `python network.py`:
  - connection stability with ICMP pings spaced out to the router and two internet servers: lost packets, minimum/average/maximum latency, jitter and a verdict;
  - DNS server comparison (current, Cloudflare, Google, Quad9, OpenDNS, AdGuard) for the same names, ranked from fastest with an indication of whether switching is worthwhile;
  - errors and discarded packets on the network adapter;
  - notes to help interpret jitter and DNS times.
- Endpoint `GET /api/network?pings=N`.

### Notes
- The test uses the Windows ICMP APIs, so it works without administrator rights, and generates less than 15 KB of traffic.
- The test's DNS queries are unencrypted (UDP 53); with encrypted DNS or local filters, real timings can differ by a few milliseconds.

## [1.1.0] - 2026-10-14

### Added
- **App icons** in the process list and in the detail panel, extracted directly from the executables (`icons.py`).
- **GPU usage** through the Windows performance counters (`gpu.py`):
  - GPU panel in the summary, with total usage, VRAM in use and the names of the graphics cards;
  - sortable GPU column in the list;
  - in the detail: GPU percentage, type of use (3D, video decoding/encoding, compute...) and dedicated and shared GPU memory.
- **"Context" section** in the detail of every process (`context.py`):
  - open windows and their titles;
  - role of the subprocesses of Chrome, Edge, Electron and Firefox;
  - the process that started it;
  - automatic startup at boot (registry, Startup folder, service start type);
  - digital signature verification, with a warning if the file is unsigned and located in the user folder, or if the signature is not valid.
- **Automatic description** for processes not in the knowledge base, based on file data, clues in the name and hosted services.
- About 130 new descriptions in `knowledge.py`: peripherals (Corsair, Focusrite, Logitech, GIGABYTE, Intel), games and anti-cheat, antivirus, VPN, databases, remote control tools and more.
- Grouping by name: summed GPU, context taken from the main instance and the role of each instance in the instances table.
- Search also considers the automatic description, the role and the window titles.

### Changed
- The row order stays fixed while the mouse is over the table, so a click does not open the wrong process when the list refreshes.
- "System Idle Process" is no longer counted as CPU consumption (it indicates free CPU).

### Fixed
- Truncated file descriptions or descriptions with stray characters (for example "Spotify 4File").
- Signature verification not working when the monitor was started from PowerShell 7 (inherited `PSModulePath` variable).
- Accented characters not read correctly from PowerShell output.
- In the detail of "System Idle Process", it appeared among its own child processes and showed network connections that were not its own.
- Child processes with no readable name now appear as "protected process".

## [1.0.0] - 2026-10-14

### Added
- First version: local Python server (`monitor.py`) with a web dashboard (`index.html`) at http://127.0.0.1:8765.
- Live process list with CPU, RAM (working set and private), disk I/O, threads and PID.
- System summary: CPU, RAM, disk, number of processes, uptime.
- Knowledge base with descriptions and a "can be closed" indication (`knowledge.py`).
- Reading of description, company, product and version from the executables' resources.
- Windows services hosted by each process, with their description.
- Warning for system processes running outside `System32`.
- On-request details: command line, parent and child processes, priority, network connections.
- Grouping by name, search, category filters, sorting by column.
- Process termination with confirmation.
- Launch files `Start Monitor.bat` and `Start as administrator.bat`.
