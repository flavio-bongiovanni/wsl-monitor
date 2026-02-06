# 🐧 WSL2 Health Monitor

Real-time dashboard to monitor your WSL2 health from Windows. Lightweight, beautiful, and designed to run on a secondary monitor.

![Dashboard Preview](https://img.shields.io/badge/status-running-00e88f?style=for-the-badge) ![Python](https://img.shields.io/badge/python-3.9+-4da6ff?style=for-the-badge&logo=python&logoColor=white) ![License](https://img.shields.io/badge/license-MIT-a855f7?style=for-the-badge)

## Why?

If you run heavy workloads inside WSL2 (like multiple Claude Code agents, Docker containers, or dev servers), you've probably wondered: **"Is my WSL about to crash?"**

This monitor answers that question with a single glance at your secondary monitor.

## Features

- **Risk Score (0-100)** — Instant freeze/crash risk indicator with color-coded levels (HEALTHY / CAUTION / WARNING / CRITICAL)
- **CPU, RAM, Swap, Disk** — Real-time gauges with color-coded progress bars
- **Live Charts** — CPU & RAM history, Network I/O, Load Average (Chart.js)
- **Top Processes** — See which processes are eating your resources
- **Network Rates** — Download/Upload speeds in real-time
- **WSL Offline Detection** — Overlay when WSL stops running
- **WebSocket** — Updates every 2 seconds, no page refresh needed
- **Dark Glassmorphism UI** — Easy on the eyes for long monitoring sessions
- **Runs on Windows** — Doesn't consume WSL2 resources

## Quick Start

### 1. Clone & Install

```bash
git clone https://github.com/flavio-bongiovanni/wsl-monitor.git
cd wsl-monitor
pip install -r requirements.txt
```

### 2. Run

```bash
python backend.py
```

Then open **http://localhost:8765** in your browser.

### 3. (Optional) Auto-start with Windows

Double-click `start-silent.vbs` to run in background, or copy it to your Windows Startup folder:

```
%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\
```

## How It Works

```
┌──────────────────┐     WSL commands      ┌──────────────┐
│  Python Backend   │ ──────────────────── │    WSL2       │
│  (Windows side)   │  /proc/stat          │   (Ubuntu)    │
│                   │  /proc/meminfo       │              │
│  FastAPI + WS     │  /proc/loadavg       └──────────────┘
└────────┬─────────┘  /proc/net/dev
         │             ps aux
         │ WebSocket
         │
┌────────┴─────────┐
│  Browser Dashboard│
│  (Chart.js)       │
│  localhost:8765   │
└──────────────────┘
```

The backend runs **entirely on the Windows side**, collecting metrics from WSL2 via `wsl -e bash -c` commands. This means it adds zero load to your WSL2 instance.

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Backend | Python 3.9+, FastAPI, Uvicorn |
| Frontend | Vanilla HTML/JS, Chart.js 4.x |
| Communication | WebSocket (real-time, 2s interval) |
| Metrics | `/proc` filesystem via WSL subprocess |
| UI Theme | Dark Glassmorphism |

## Configuration

Edit these constants in `backend.py`:

```python
COLLECT_INTERVAL = 2   # seconds between updates
HISTORY_MAX = 150      # data points to keep (~5 min at 2s)
```

The server runs on port **8765** by default. Change it in the `uvicorn.run()` call at the bottom of `backend.py`.

## Risk Score Algorithm

The risk score (0-100) is calculated from:

| Factor | Max Points | Thresholds |
|--------|-----------|------------|
| CPU | 30 | >70% elevated, >85% high, >95% critical |
| RAM | 35 | >70% elevated, >85% high, >95% critical |
| Swap | 20 | >25% in use, >50% high, >80% nearly full |
| Load Avg | 15 | >1x cores heavy, >2x overloaded, >3x severe |

Levels: **HEALTHY** (0-24) / **CAUTION** (25-49) / **WARNING** (50-74) / **CRITICAL** (75-100)

## Requirements

- Windows 10/11 with WSL2
- Python 3.9+
- A running WSL2 distribution

## License

MIT
