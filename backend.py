"""
WSL2 Health Monitor - Backend
Collects metrics from WSL2 via subprocess commands (runs on Windows side)
and serves a real-time dashboard via WebSocket.
"""

import asyncio
import json
import subprocess
import time
import os
import re
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

app = FastAPI(title="WSL2 Health Monitor")

# Serve static files (frontend)
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
COLLECT_INTERVAL = 2  # seconds between metric collections
HISTORY_MAX = 150     # keep last N data points (~5 min at 2s interval)

# History buffers
history: dict[str, list] = {
    "cpu": [],
    "ram": [],
    "swap": [],
    "disk": [],
    "net_rx": [],
    "net_tx": [],
    "load_1": [],
    "load_5": [],
    "load_15": [],
    "timestamps": [],
}

# Connected WebSocket clients
clients: set[WebSocket] = set()


# ---------------------------------------------------------------------------
# WSL command helpers
# ---------------------------------------------------------------------------
def run_wsl_command(cmd: str, timeout: float = 5.0) -> str | None:
    """Run a command inside WSL and return stdout, or None on failure."""
    try:
        result = subprocess.run(
            ["wsl", "-e", "bash", "-c", cmd],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None


def check_wsl_running() -> bool:
    """Check if WSL is currently running."""
    try:
        result = subprocess.run(
            ["wsl", "--list", "--running"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        # Filter out empty lines and header
        lines = [l.strip() for l in result.stdout.replace('\x00', '').splitlines() if l.strip()]
        # At least header + one distro
        return len(lines) >= 2
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return False


# ---------------------------------------------------------------------------
# Metric collection
# ---------------------------------------------------------------------------
def collect_cpu() -> dict:
    """Collect CPU usage from /proc/stat (percentage)."""
    raw = run_wsl_command(
        r"head -1 /proc/stat && sleep 0.3 && head -1 /proc/stat"
    )
    if not raw:
        return {"percent": 0.0, "cores": 0}

    lines = [l for l in raw.splitlines() if l.startswith("cpu ")]
    if len(lines) < 2:
        return {"percent": 0.0, "cores": 0}

    def parse_cpu_line(line: str) -> list[int]:
        return [int(x) for x in line.split()[1:]]

    v1, v2 = parse_cpu_line(lines[0]), parse_cpu_line(lines[1])
    delta = [b - a for a, b in zip(v1, v2)]
    total = sum(delta)
    idle = delta[3] if len(delta) > 3 else 0
    percent = round((1 - idle / max(total, 1)) * 100, 1)

    cores_raw = run_wsl_command("nproc")
    cores = int(cores_raw) if cores_raw and cores_raw.isdigit() else 0

    return {"percent": percent, "cores": cores}


def collect_memory() -> dict:
    """Collect RAM and swap from /proc/meminfo."""
    raw = run_wsl_command("cat /proc/meminfo")
    if not raw:
        return {
            "ram_total": 0, "ram_used": 0, "ram_percent": 0.0,
            "swap_total": 0, "swap_used": 0, "swap_percent": 0.0,
        }

    info = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            key = parts[0].rstrip(":")
            info[key] = int(parts[1])  # kB

    ram_total = info.get("MemTotal", 0)
    ram_free = info.get("MemAvailable", info.get("MemFree", 0))
    ram_used = ram_total - ram_free
    swap_total = info.get("SwapTotal", 0)
    swap_free = info.get("SwapFree", 0)
    swap_used = swap_total - swap_free

    return {
        "ram_total": ram_total,
        "ram_used": ram_used,
        "ram_percent": round(ram_used / max(ram_total, 1) * 100, 1),
        "swap_total": swap_total,
        "swap_used": swap_used,
        "swap_percent": round(swap_used / max(swap_total, 1) * 100, 1),
    }


def collect_disk() -> dict:
    """Collect disk usage for WSL root filesystem."""
    raw = run_wsl_command("df -k / | tail -1")
    if not raw:
        return {"total": 0, "used": 0, "percent": 0.0}

    parts = raw.split()
    if len(parts) < 5:
        return {"total": 0, "used": 0, "percent": 0.0}

    total = int(parts[1])
    used = int(parts[2])
    percent_str = parts[4].rstrip("%")
    percent = float(percent_str) if percent_str.replace(".", "").isdigit() else 0.0

    return {"total": total, "used": used, "percent": percent}


def collect_load() -> dict:
    """Collect load averages."""
    raw = run_wsl_command("cat /proc/loadavg")
    if not raw:
        return {"load_1": 0.0, "load_5": 0.0, "load_15": 0.0}

    parts = raw.split()
    return {
        "load_1": float(parts[0]) if len(parts) > 0 else 0.0,
        "load_5": float(parts[1]) if len(parts) > 1 else 0.0,
        "load_15": float(parts[2]) if len(parts) > 2 else 0.0,
    }


def collect_network() -> dict:
    """Collect network RX/TX bytes from /proc/net/dev."""
    raw = run_wsl_command("cat /proc/net/dev")
    if not raw:
        return {"rx_bytes": 0, "tx_bytes": 0}

    rx_total = 0
    tx_total = 0
    for line in raw.splitlines():
        if ":" not in line or "lo:" in line:
            continue
        parts = line.split(":")[1].split()
        if len(parts) >= 9:
            rx_total += int(parts[0])
            tx_total += int(parts[8])

    return {"rx_bytes": rx_total, "tx_bytes": tx_total}


_prev_net = {"rx": 0, "tx": 0, "time": 0.0}


def collect_network_rate() -> dict:
    """Compute network rate (bytes/sec) from two readings."""
    net = collect_network()
    now = time.time()
    dt = now - _prev_net["time"] if _prev_net["time"] > 0 else 1.0
    dt = max(dt, 0.1)

    # Skip first reading (no previous data to compare)
    if _prev_net["time"] == 0:
        _prev_net["rx"] = net["rx_bytes"]
        _prev_net["tx"] = net["tx_bytes"]
        _prev_net["time"] = now
        return {"rx_rate": 0, "tx_rate": 0}

    rx_rate = max(0, (net["rx_bytes"] - _prev_net["rx"]) / dt)
    tx_rate = max(0, (net["tx_bytes"] - _prev_net["tx"]) / dt)

    _prev_net["rx"] = net["rx_bytes"]
    _prev_net["tx"] = net["tx_bytes"]
    _prev_net["time"] = now

    return {"rx_rate": round(rx_rate), "tx_rate": round(tx_rate)}


def collect_top_processes(n: int = 8) -> list[dict]:
    """Get top N processes by CPU usage inside WSL."""
    raw = run_wsl_command(
        f"ps aux --sort=-%cpu | head -n {n + 1}"
    )
    if not raw:
        return []

    lines = raw.splitlines()
    if len(lines) < 2:
        return []

    procs = []
    for line in lines[1:]:
        parts = line.split(None, 10)
        if len(parts) >= 11:
            procs.append({
                "user": parts[0],
                "pid": parts[1],
                "cpu": parts[2],
                "mem": parts[3],
                "command": parts[10][:80],
            })
    return procs


def collect_uptime() -> str:
    """Get WSL uptime."""
    raw = run_wsl_command("uptime -p")
    return raw if raw else "unknown"


def calculate_risk_level(cpu: dict, mem: dict, swap: dict, load: dict, cores: int) -> dict:
    """
    Calculate a risk score 0-100 for WSL2 freezing/crashing.
    Returns risk score, level, and explanation.
    """
    score = 0.0
    reasons = []

    # CPU risk (max 30 points)
    cpu_pct = cpu.get("percent", 0)
    if cpu_pct > 95:
        score += 30
        reasons.append("CPU critically high")
    elif cpu_pct > 85:
        score += 20
        reasons.append("CPU very high")
    elif cpu_pct > 70:
        score += 10
        reasons.append("CPU elevated")

    # RAM risk (max 35 points) — most important for WSL2
    ram_pct = mem.get("ram_percent", 0)
    if ram_pct > 95:
        score += 35
        reasons.append("RAM critically full")
    elif ram_pct > 85:
        score += 25
        reasons.append("RAM very high")
    elif ram_pct > 70:
        score += 12
        reasons.append("RAM elevated")

    # Swap risk (max 20 points)
    swap_pct = swap.get("swap_percent", 0) if swap.get("swap_total", 0) > 0 else 0
    if swap_pct > 80:
        score += 20
        reasons.append("Swap nearly full")
    elif swap_pct > 50:
        score += 12
        reasons.append("Swap usage high")
    elif swap_pct > 25:
        score += 5
        reasons.append("Swap in use")

    # Load average risk (max 15 points)
    load_1 = load.get("load_1", 0)
    if cores > 0:
        load_ratio = load_1 / cores
        if load_ratio > 3.0:
            score += 15
            reasons.append("System severely overloaded")
        elif load_ratio > 2.0:
            score += 10
            reasons.append("System overloaded")
        elif load_ratio > 1.0:
            score += 5
            reasons.append("System under heavy load")

    score = min(100, score)

    if score >= 75:
        level = "CRITICAL"
    elif score >= 50:
        level = "WARNING"
    elif score >= 25:
        level = "CAUTION"
    else:
        level = "HEALTHY"

    return {
        "score": round(score),
        "level": level,
        "reasons": reasons if reasons else ["All systems nominal"],
    }


# ---------------------------------------------------------------------------
# Collect all metrics
# ---------------------------------------------------------------------------
def collect_all_metrics() -> dict:
    """Collect all metrics in one pass."""
    wsl_running = check_wsl_running()

    if not wsl_running:
        return {
            "wsl_running": False,
            "timestamp": datetime.now().isoformat(),
            "error": "WSL is not running",
        }

    cpu = collect_cpu()
    mem = collect_memory()
    disk = collect_disk()
    load = collect_load()
    net = collect_network_rate()
    procs = collect_top_processes()
    uptime = collect_uptime()

    risk = calculate_risk_level(
        cpu, mem,
        {"swap_percent": mem["swap_percent"], "swap_total": mem["swap_total"]},
        load,
        cpu["cores"],
    )

    timestamp = datetime.now().isoformat()

    # Update history
    history["cpu"].append(cpu["percent"])
    history["ram"].append(mem["ram_percent"])
    history["swap"].append(mem["swap_percent"])
    history["disk"].append(disk["percent"])
    history["net_rx"].append(net["rx_rate"])
    history["net_tx"].append(net["tx_rate"])
    history["load_1"].append(load["load_1"])
    history["load_5"].append(load["load_5"])
    history["load_15"].append(load["load_15"])
    history["timestamps"].append(timestamp)

    # Trim history
    for key in history:
        if len(history[key]) > HISTORY_MAX:
            history[key] = history[key][-HISTORY_MAX:]

    return {
        "wsl_running": True,
        "timestamp": timestamp,
        "cpu": cpu,
        "memory": mem,
        "disk": disk,
        "load": load,
        "network": net,
        "processes": procs,
        "uptime": uptime,
        "risk": risk,
        "history": {k: v[-60:] for k, v in history.items()},  # send last 60 points
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/metrics")
async def get_metrics():
    """REST endpoint for one-time metric fetch."""
    return collect_all_metrics()


@app.get("/api/wslconfig")
async def get_wslconfig():
    """Read .wslconfig settings if they exist."""
    config_path = Path.home() / ".wslconfig"
    if config_path.exists():
        return {"exists": True, "content": config_path.read_text(encoding="utf-8")}
    return {"exists": False, "content": ""}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        # Send initial data immediately
        data = collect_all_metrics()
        await ws.send_json(data)

        while True:
            # Wait for either a message from client or timeout
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=COLLECT_INTERVAL)
                # Client can send "refresh" to force an update
                if msg == "refresh":
                    data = collect_all_metrics()
                    await ws.send_json(data)
            except asyncio.TimeoutError:
                # Regular interval update
                data = collect_all_metrics()
                await ws.send_json(data)
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn

    print("=" * 60)
    print("  WSL2 Health Monitor")
    print("  Open http://localhost:8765 in your browser")
    print("=" * 60)
    uvicorn.run(app, host="0.0.0.0", port=8765, log_level="info")
