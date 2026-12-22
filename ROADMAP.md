# Roadmap

Planned ideas and improvements, in rough order of priority. No date is guaranteed.

## Next version (2.2)

- [ ] **Interface translations** with a language selector (Italian first). Today the interface is English only; only Crash Analyzer reports are available in both Italian and English.
- [ ] Crash Analyzer: comparison between two reports (before and after an intervention).
- [ ] **Temperatures** of CPU and GPU, where the sensors are accessible (for example through LibreHardwareMonitor, if present), also in Crash Analyzer reports.
- [ ] **Historical charts** of resources: CPU, RAM, GPU and network over the last few minutes, for the system and for a single process.
- [ ] **Network traffic per process** (download/upload in KB/s), not just the list of connections.
- [ ] **Background network test** at regular intervals, with a history of loss and jitter for intermittent problems.
- [ ] DNS test on encrypted servers (DoH/DoT) and over IPv6 as well.
- [ ] PC check-up: optional, on-request check of the latest graphics driver versions on the vendors' sites.
- [ ] Game mode: automatic activation when a chosen game starts.

## Later versions

- [ ] **Process tree**: hierarchical parent → child view.
- [ ] **Scheduled tasks**: show whether a process was started by a scheduled task, and list them in the Optimization tab.
- [ ] **Configurable alerts**: notification when a process exceeds a CPU, RAM or GPU threshold for too long.
- [ ] **Export** of the process snapshot, the PC check-up and the journal to CSV or JSON.
- [ ] **Additional process actions**: open file folder, change priority, suspend/resume.
- [ ] Automatic refresh of the "Context" section while the detail panel is open.
- [ ] Continuous expansion of the knowledge base (`knowledge.py`).
- [ ] Optional check of unknown executables on reputation services (for example a hash lookup on VirusTotal), only on explicit request.

## Technical improvements

From the code review:

- [ ] **Changes interrupted by a power cut**: write the Journal entry before the change, so that it can be undone even if the monitor is closed by force.
- [ ] Warning when undoing a change that a newer one has replaced.
- [ ] Dashboard: no horizontal scrolling on very narrow windows; check with a screen reader.
- [ ] Crash Analyzer: split the script into functions that can be tested one by one.

Other:

- [ ] Single executable (for example with PyInstaller), runnable without installing Python.
- [ ] GPU counter reading that includes newly started processes right away.
- [ ] Persistent settings (port, refresh interval, visible columns).
- [ ] Cleanup: read the real location of the npm, pip, Yarn and pnpm caches (today the default folder is measured; for uv this is already the case).

## Done

- [x] Undo of changes that stop halfway, more cautious deletions, keyboard use and accessibility, lighter dashboard and process reading, tests for every module (unreleased)
- [x] Cleanup: **large files** on disk by category and a deletable "left unused" group (2.1)
- [x] **Optimization** tab (PC check-up) with reversible fixes, **guided cleanup**, **game mode**, before/after **benchmark**, **Journal** with undo, sentinel **history**, **notification-area icon** with notifications and **automatic startup** (2.0)
- [x] Integrated Crash Analyzer, bilingual, with a sentinel for critical events and the "System health" tab (1.3)
- [x] Live network speed, connection stability test and DNS server comparison (1.2)
- [x] App icons (1.1)
- [x] GPU usage per process and in total (1.1)
- [x] In-depth descriptions for unknown processes and the "Context" section (1.1)
- [x] Basic dashboard with descriptions, resources and services (1.0)
