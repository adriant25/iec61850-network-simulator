# IEC 61850 Substation Network Simulator

A discrete-event simulation (DES) tool for modeling and analyzing communication network performance in IEC 61850 digital substations. Developed as part of a research thesis on event-driven dynamic reliability assessment for the **Breaker Failure (50BF)** protection scheme.

## What it does

The simulator models packet transmission across Process Bus (PB) and Station Bus (SB) switch fabrics, including:

- **Sampled Values (SV)** — periodic high-frequency traffic from Merging Units
- **GOOSE** — event-driven fault/trip messages with exponential retransmission bursts (IEC 61850-compliant)
- **PTP** — Precision Time Protocol synchronization traffic
- **Priority queuing** — 7-level 802.1Q/802.1p priority scheduling
- **VLAN-based forwarding** — per-switch VLAN tables loaded from Excel input files
- **Fault injection** — scheduled fault events that trigger GOOSE burst sequences
- **Buffer overflow** — drop-tail policy (drops newest lowest-priority packet at 4 MB per port)

Both buses are simulated in parallel. Results are exported as Excel KPI files and interactive Plotly HTML charts.

## Requirements

```bash
pip install -r requirements.txt
```

Dependencies: `pandas`, `PyQt5`, `tqdm`, `matplotlib`, `xlsxwriter`, `networkx`, `plotly`, `pyvista`, `nbformat`

## How to run

```bash
# Auto-installs missing packages, then launches the simulator
python run.py

# If dependencies are already installed
python main.py
```

The simulator is fully interactive — it prompts for all parameters at startup (simulation time, VLAN IDs, priorities, sampling frequency, random seed, number of runs, etc.).

## Input files (`Inputs/`)

| File | Description |
|---|---|
| `pb_switches.xlsx` / `sb_switches.xlsx` | Switch topology: equipment, ports, link speeds (Mbps) |
| `pb_vlans.xlsx` / `sb_vlans.xlsx` | VLAN membership per switch |
| `sv_traffic.xlsx` | SV flow definitions (source, destination, bytes, VLAN, priority) |
| `goose_pb_traffic.xlsx` / `goose_sb_traffic.xlsx` | GOOSE flow definitions with T0/T1 retransmission timing |
| `goose_faults.xlsx` | Fault injection schedule (equipment, flow, bus, time) |
| `goose_responses.xlsx` | Response flow map triggered by each fault |

## Output (`Results/`)

- `KPIs_PB_run_N.xlsx` / `KPIs_SB_run_N.xlsx` — per-link throughput (Mbps by priority), average delay, packet loss per run
- `KPIs_PB_aggregate.xlsx` / `KPIs_SB_aggregate.xlsx` — aggregated stats across all runs
- Interactive Plotly HTML charts (queue depth, throughput over time)

## Architecture

```
main.py
  ├── data_loader.py       → load Excel input files
  ├── io_handler.py        → initialize queue/data structures
  ├── traffic_generator.py → generate SV, GOOSE, PTP packets
  ├── simulation_core.py   → main time-step loop
  │     ├── GOOSE state-change detection + retransmission burst
  │     ├── Priority output queue scheduling (7→1)
  │     ├── Input queue selection
  │     ├── VLAN-based switch forwarding
  │     ├── Equipment-to-port transmission
  │     └── Fault injection
  ├── analysis.py          → compute throughput/delay KPIs
  ├── reporting.py         → Excel + Plotly output
  └── visualization.py     → 3D PyVista network topology render
```

## Key findings

The simulator was used to study scalability of the 50BF protection scheme from 1 to 10 bays. A **performance cliff** was observed at 9 bays on 100 Mbps inter-switch trunks, where mean SV latency jumps from ~27 µs to ~35 ms — violating the 3 ms IEC 61850-8-1 limit. Upgrading trunks to 1 Gbps restores sub-millisecond latencies.

## IEC 61850 latency thresholds

| Traffic type | Limit |
|---|---|
| Sampled Values (SV) | 3 ms |
| GOOSE | 4 ms |
