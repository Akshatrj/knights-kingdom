# Dynamic Cluster Scalability & Infrastructure Limits

## Software Architecture (No Artificial Limits)

The Junkyard Edge AI cluster stack (`edge/discovery.py`, `edge/scheduler.py`, `edge/cluster.py`, and the dashboard Command Center) uses unbounded dynamic collections (`list`, `dict`, `set`) throughout:

- **Discovery (`DeviceInventory`):** Aggregates an arbitrary number of devices from `AdbDiscoveryBackend`, `MockDiscoveryBackend`, or additional backends without any fixed device count.
- **Selection (`ClusterManager`):** Maintains three distinct groups—**Available Devices**, **Selected Devices**, and **Active Workers**—for any subset of devices (`1..N`). Unselected or excluded devices never receive staged models or inference tasks.
- **Scheduling (`schedule_cluster`):** Evaluates heterogeneous devices (unequal RAM, CPU score, link bandwidth, and battery temperature), computes proportional partition ratios, and performs marginal-benefit analysis to warn when adding an extra device hurts latency or decode throughput.

## Practical Infrastructure Limits (Measured / Hardware-Bound)

Any practical maximum phone count comes from physical and OS infrastructure rather than application code:

1. **USB Host Controller Endpoints:** Consumer xHCI USB 3.x host controllers typically cap active endpoints (commonly 32–96 endpoints across hubs, where each ADB device consumes multiple endpoints).
2. **ADB Daemon & Port Forwarding:** `adb` tracks devices over USB/TCP; large hubs require powered USB hubs to avoid brownouts and USB disconnects.
3. **Operating System File Descriptors:** Each worker connection and log/telemetry handle consumes file descriptors (`ulimit -n`).
4. **Device Memory & Storage:** Each participating worker must satisfy the minimum worker RAM floor (`512 MiB` available) and hold its allocated model slice.
5. **Interconnect & Inference Backend Overhead:** With `llama.cpp` distributed/RPC execution, inter-node activation transfers scale with `N - 1` hops. On USB 2.0 (~320 Mbps effective) or congested Wi-Fi, adding weak or slow-link phones can reduce single-stream decode throughput even when total RAM capacity increases.
6. **Live Redistribution:** The current `llama.cpp` backend does **not** support live partition redistribution during active inference; `ClusterManager` enforces stopping active inference before reconfiguring or rebalancing.

## Mock vs. Real Multi-Device Evidence

- **Mock tests (`MockDiscoveryBackend`):** Tagged `simulated=True` and `mode="SIMULATED"`. Used to verify arbitrary cluster sizes (1, 2, 3, 4, 5, 8+ devices), subset selection, disconnects, and scheduler math.
- **Real hardware tests (`AdbDiscoveryBackend`):** Tagged `simulated=False` and `mode="REAL_DEVICE"`. Only physical phone runs count as `REAL_DEVICE` evidence.
