⚠️ **Active Development Notice** This project is under active development. APIs and internal structures may evolve as we continuous align cross-team requirements.

# Sapas
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
![Open Source](https://img.shields.io/badge/Open%20Source-%E2%9D%A4-brightgreen)
![Price](https://img.shields.io/badge/Price-100%25%20Free-blue)

> **Sapas** /sa'paʃ/ — Inspired by the phrase for *"Bravo! Well done!"* Our goal is simple: automate your hardware tests seamlessly from early-stage bring-up to high-throughput production.

A unified hardware test automation platform for the entire product lifecycle — bridging the gap between RD verification, CI/CD Hardware-in-the-Loop (HIL) testing, factory production, and RMA diagnostics.

---

### 🎉 100% Free & Open Source 
**sapas** is completely free and open-source under the MIT license! You can freely clone it, modify it, and use it in your personal projects or commercial factory production lines without any cost.

![Sapas Interactive TUI Dashboard](https://raw.githubusercontent.com/kumamodo/sapas/main/docs/images/tui_screenshot.png)

### 📊 100% Offline Station Quality Dashboard (`sapas summary`)
Zero external servers required — Sapas records every run into a local SQLite database and generates an interactive single-file HTML analytics dashboard (Yield Trends, Top Failures Pareto, Retest & False-Fail Analysis, and Item SPC).

![Sapas Station Quality Dashboard](https://raw.githubusercontent.com/kumamodo/sapas/main/docs/images/summary_dashboard.png)

## The Problem It Solves: The Lifecycle Fragmentation

In the lifecycle of hardware product development, testing is often fragmented across different teams and phases:

1. **RD (Research & Development)** writes custom validation scripts in the lab to bring up the hardware and run sweeps.
2. **QA/TE (Quality Assurance & Test Engineering)** re-writes validation test benches for regression and reliability testing.
3. **PE (Production/Manufacturing)** struggles to deploy a frankenstein framework on the shop floor, leading to untraceable bugs and heavy maintenance.
4. **RMA (Return Merchandise Authorization)** uses different ad-hoc tools to diagnose returned devices.

**Sapas** is built to break these silos. It is NOT just another "high-performance" runner; it is a **unified hardware testing platform** designed to be the single source of truth from early engineering labs to continuous assembly lines and service centers.

---

## 🎯 Target Scenarios: Beyond the Factory Floor

Sapas's decoupled architecture makes it versatile across multiple stages of hardware development:

* **🔬 RD Lab & Characterization**: Sweep testing, calibration, and characterization (e.g., PVT testing) without writing boilerplate logging or reporting logic.
* **🤖 CI/CD & HIL (Hardware-in-the-Loop)**: Run daily smoke tests or firmware regression validation on physical test benches automatically on every code commit.
* **🏭 Factory Production Lines**: Station looping, operator-friendly TUI, barcode serial number bindings, and secure data convergence for shopfloor databases.
* **🔧 RMA & Field Service Diagnostics**: A lightweight, terminal-based TUI tool for repair centers to run step-by-step guided hardware diagnostics on technicians' laptops.

---

## Core Philosophy: Unified Architecture

Sapas provides a clean abstraction layer that allows RD, TE, and Factory operators to speak the exact same language:

* **For RD (Lab Verification)**: It acts as a structured environment to write modular `TestItem` blocks using standard protocols (SSH, ADB, UART) without worrying about factory databases or UI rendering.
* **For TE (Deployment & Criteria)**: It separates test logic from standard criteria. TE can shift test limits or sequencing via dynamic configuration files (YAML/CSV) without touching the core code written by RD.
* **For Factory Control & Automation**: It wraps everything into a robust, operator-friendly CLI/TUI environment. It handles continuous looping, serial number inputs, and data hygiene automatically.

---

## Why Sapas?

* **Bridge the Gap**: Run the exact same Python test code from early lab validation directly on the factory line or in CI/CD regression.
* **Separation of Concerns**:
  * **RD** owns the **Logic** (how to talk to the hardware).
  * **TE** owns the **Criteria & Sequence** (pass/fail limits and test order).
  * **Sapas Engine** owns the **Infrastructure** (logging, UI, data convergence, and connection pools).
* **Defensive by Design**: Enforces strict data normalization and contract checks (`sapas.var.require`) so lab scripts don't break on the shop floor.
* **Industrial Safety & Remote Interlock**: Built-in **Station Guard** locks the local station display during remote SSH maintenance, blocks accidental MES uploads, and provides an on-site emergency brake.
* **Offline HTML Reports & Local Yield Analytics**: Every run outputs a self-contained single-file HTML report (auto-expanding failures) and logs to a local SQLite database for `sapas summary` dashboards.
* **Noise-Free CLI**: Unified `rich` terminal output with clear visual markers (`✓` / `❌`) so engineers and operators can read station health at a glance.

<details>
<summary>Technical highlights: HTML report structure &amp; local SQLite dashboard</summary>

* **Standalone HTML Report** (`output/{SN}/{SN}_{Timestamp}_{PASS|FAIL|STOP}.html`): 100% offline with zero external CDN dependencies; includes Fixture ID, Retest counter, collapsible per-script (`[+] script.py`) measurement tables (auto-expanded on failure/crash with per-script duration), and embedded raw console logs.
* **Local SQLite Station DB &amp; Dashboard** (`output/sapas_local_{STATION}_{FIXTURE_ID}.db`): Records every cycle in `< 2ms` (SQLite `WAL` mode) with indexed summary columns + full JSON measurement snapshots. Run `sapas summary` (or `sapas summary <path/to/file.db>`) to generate `station_summary_{STATION}_{FIXTURE_ID}.html` with in-browser date/status/search filtering, real-time FPY &amp; yield recalculation, Top Failures Pareto, throughput trends, and a **Database Snapshot Modal** that works even after raw folders are archived to FTP/NAS. See [Architecture](./docs/en/02_architecture.md) for details.

</details>

---

## 🌐 Documentation / 說明文件

Explore the full guides in your preferred language:

* 🇺🇸 **[English Documentation](./docs/en/README.md)**
  * [Quick Start](./docs/en/01_quick_start.md) | [Architecture](./docs/en/02_architecture.md) | [Station Loop Mode](./docs/en/07_how_to_build_a_station.md) | [Station Guard & Remote Maintenance](./docs/en/10_station_guard_guide.md)
* 🇹🇼 **[繁體中文說明文件](./docs/zh/README.md)**
  * [快速開始](./docs/zh/01_quick_start.md) | [架構設計](./docs/zh/02_architecture.md) | [生產線站點部署](./docs/zh/07_how_to_build_a_station.md) | [現場防護與遠端維護手冊](./docs/zh/10_station_guard_guide.md)

---

## Core Concepts

* **Sequence-Driven Framework**: Test paths are decoupled from implementation. Sequences are orchestrated via configuration files, allowing rapid updates on the shop floor.
* **Unified Result Manager & HTML Reporter**: Eliminates fragmentation in telemetry. Every single test module feeds into a standardized data model and self-contained HTML diagnostic report, ensuring tracking stability across all shifts.
* **Multi-Protocol Link Layer**: Built-in support for standard engineering interfaces (**ADB**, **UART**, and **SSH**) so teams don't reinvent connection wrappers.
* **Active Station Interlock**: Coordinated physical desktop guard and runtime engine preventing cross-continent collisions between remote R&D maintenance and on-site line operators.

---

## 🛡️ Station Guard: Active Industrial Safety & Remote Interlock

In modern manufacturing, remote R&D and test engineers frequently connect via SSH to on-site or overseas station fixtures for calibration and diagnostics. This introduces severe physical hazards (operators touching moving parts unaware) and data risks (accidental injection of debug test records into production MES).

**Sapas Station Guard** provides an out-of-the-box, cross-session safety interlock system:

* 🚨 **Physical Desktop Interlock**: Pops up a topmost, fullscreen red warning window and traps mouse/keyboard focus on the physical station monitor during remote sessions.
* 🛡️ **Zero MES Contamination**: Remote test runs automatically override `ENABLE_SHOPFLOOR=False`, ensuring debug data never pollutes official factory databases.
* 🛑 **Emergency Brake**: If an on-site supervisor enters an authorized override sequence on the physical keyboard, all active remote test runners are immediately halted.
* ⚡ **Zero-Touch Commissioning**: Built-in Windows Task Scheduler registration (`sapas guard install`) effortlessly handles Windows Session 0 isolation without manual service configuration.

```bash
# Station PC commissioning (Run once as Administrator)
sapas guard install

# Remote maintenance from engineer's laptop
sapas guard lock -m "RD remote diagnosing camera sensor"
sapas run_sensor_check.py
sapas guard unlock
```

> 📖 For full architecture, OpenSSH configuration, and on-site override SOPs, see the [Station Guard & Remote Maintenance Guide](./docs/en/10_station_guard_guide.md) (繁中: [現場防護與遠端維護手冊](./docs/zh/10_station_guard_guide.md)).

---

## Installation & Getting Started

To install or update Sapas in editable mode for cross-team development (this automatically updates dependencies such as `textual`):

```bash
# 1. Clone the repository and install Sapas
git clone https://github.com/kumamodo/sapas.git
cd sapas
pip install -e .

# 2. Go to the example project folder (CRITICAL!)
cd example/

# 3. Run the automation platform (Choose one mode below)
# Mode A: Standard CLI Mode
sapas --project Alishan --station Function

# Mode B: Interactive TUI Dashboard (Recommended for Stations)
sapas --project Alishan --station Function --tui
```

## Factory/Station Deployment (Recommended)

Alternatively, to avoid typing long arguments, you can pre-define your target environment inside `site_infra.yaml`:

```yaml
# site_infra.yaml (Example for Alishan)
PROJECT_NAME: Alishan
STATION_NAME: Function
```

Once this file is set up, simply navigate to that project directory (`example/`) and execute the bare command:

```bash
sapas
# or for TUI dashboard
sapas --tui
```

## Advanced Development & Debugging

Single-Step Script Execution (Isolated Testing)

During development or factory-line debugging, you do not need to run the entire station testing loop just to verify a single modification. \*\*Sapas\*\* allows you to execute any individual \`TestItem\` or \`ActionItem\` script independently right from your project root directory.  Simply open your terminal at the project root and pass the filename directly to the \`sapas\` CLI:

```bash
sapas get_os_name.py
```

### Station Yield & Quality Summary Dashboard (`sapas summary`)

Generate and open a self-contained, interactive HTML yield and failure analytics dashboard directly from the station's local SQLite database (`output/sapas_local_{STATION}_{FIXTURE_ID}.db`) or any `.db` file downloaded from a production line:

```bash
# Auto-detect the latest local database in output/ and open the dashboard
sapas summary

# Or pass a specific .db file path directly (e.g., downloaded from a station PC)
sapas summary ~/Downloads/sapas_local_FAN_44205100.db
```

