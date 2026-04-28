# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Does

**SimuladorLRC** is a discrete-event network simulator for IEC 61850 substation communication networks (Process Bus and Station Bus). It models packet transmission, priority queuing, GOOSE fault bursts, and VLAN-based forwarding across switch fabrics. It is written for research/thesis purposes.

## How to Run

```bash
# Install dependencies and launch simulator
python run.py

# Or, if dependencies are already installed:
python main.py
```

The simulator is fully interactive: it prompts the user for all parameters at startup (simulation time, VLAN IDs, priorities, sampling frequency, random seed, etc.). Input files are loaded from the `Inputs/` folder.

## Key Dependencies

```
pandas, PyQt5, tqdm, matplotlib, xlsxwriter, networkx, plotly, pyvista, nbformat
```

`run.py` auto-installs missing packages before launching.

## Architecture

### Execution Pipeline

```
main.py
  ├── data_loader.py       → load all Excel input files
  ├── io_handler.py        → initialize per-equipment/priority data structures
  ├── traffic_generator.py → generate SV, GOOSE, PTP packets
  ├── [MAIN LOOP]          → simulation_core.py (step through time)
  │     ├── process_goose_logic()         state-change detection + response burst
  │     ├── process_output_queues()       priority 7→1 transmission
  │     ├── process_input_queues()        ready packet selection
  │     ├── process_switch_forwarding()   VLAN lookup → output queue insertion
  │     ├── process_equipment_to_port()   source → switch input port
  │     └── process_faults()              scheduled fault injection + burst generation
  ├── analysis.py          → compute throughput/delay KPIs
  ├── reporting.py         → write Excel KPI files + interactive Plotly charts
  └── visualization.py     → 3D PyVista network topology render
```

### Time Step

`delta_t = (10 bytes × 8 bits) / (highest_link_speed_bps)`. At 1 Gbps this is ~8 ns, so a 10-second simulation runs ~1.25 billion steps. Keep this in mind before increasing simulation time.

### Packet Representation

Packets are plain tuples — **not objects**:
```
(size, vlan, priority, source, type, flow_id, route_list, state, sequence, timestamp, ...arrival_times)
```
- `packet[2]` = priority (1–7, 7 is highest)
- `packet[6]` = route list (used for loop detection)
- `packet[-1]` = latest arrival timestamp (queues are sorted by this)

### Queue Structures

```python
input_port_packets[equipment][priority]  = [sorted_packets]   # sorted by arrival time
output_port_packets[equipment][priority] = [sorted_packets]
```

Both buses (PB and SB) are simulated in parallel with separate copies of all data structures.

### GOOSE Burst Pattern (IEC 61850)

After a state change, packets are emitted at T_min, T_min, 2×T_min, 4×T_min… doubling until T_max is reached, then heartbeat resumes at T_max.

### Buffer Overflow Policy

When a port buffer exceeds `port_buffer_size` (default 4 MB), the **newest, lowest-priority** packet is dropped. Lost packets are tracked per equipment per bus.

## Input Files (`Inputs/`)

| File | Contents |
|------|----------|
| `pb_switches.xlsx` / `sb_switches.xlsx` | One sheet per switch; columns: EQUIPMENT, TYPE, PORT, LINK (Mbps) |
| `pb_vlans.xlsx` / `sb_vlans.xlsx` | One sheet per switch; columns: VLAN ID, PORTS (semicolon-separated) |
| `sv_traffic.xlsx` | SV flow definitions: FLOW ID, SOURCE, DESTINATION(S), BYTES, VLAN, PRIORITY |
| `goose_pb_traffic.xlsx` / `goose_sb_traffic.xlsx` | GOOSE flows, adds T0 (Tmax s) and T1 (Tmin ms) columns |
| `goose_faults.xlsx` | Fault schedule: EQUIPMENT, FLOW ID, BUS, TIME (seconds) |
| `goose_responses.xlsx` | Response map: triggered flow IDs per bus when a flow state changes |

## Output Files (`Results/`)

- `KPIs_PB.xlsx` / `KPIs_SB.xlsx` — per-link throughput (Mbps by priority), average delay, switch processing time, packet loss
- `Results/Detailed_Plots/` — interactive Plotly HTML graphs (queue depth, throughput over time) and raw Excel data exports

## Important Constants (in `main.py`)

```python
port_buffer_size           = 4_000_000   # bytes per port
switch_processing_speed    = 1e9         # bps
equipment_processing_speed = 1e9         # bps
```
