"""Dynamic selected-device cluster formation and worker lifecycle management."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from .config import EdgeError
from .discovery import AdbDiscoveryBackend, DeviceInfo, DeviceInventory, MockDiscoveryBackend
from .models import model_path as default_model_path
from .provisioner import (
    BOOTSTRAP_MAX_ATTEMPTS,
    CompositeProvisioner,
    ProvisioningStage,
    WorkerProvisionState,
)
from .scheduler import (
    DistributionPlan,
    WorkerAllocation,
    check_compatibility,
    resolve_model_profile,
    schedule_cluster,
)


@dataclass
class WorkerState:
    """Runtime state of an active cluster worker."""

    device_id: str
    label: str
    status: str  # "running" | "stopped" | "disconnected"
    partition_ratio: float
    allocated_ram_mb: int
    simulated: bool
    staged_model: str | None = None
    tasks_executed: int = 0
    started_at: float = field(default_factory=time.time)
    local_port: int | None = None
    base_url: str | None = None
    execution_mode: str = "simulated"

    def to_dict(self) -> dict:
        return asdict(self)


class ClusterManager:
    """Manages Available Devices, Selected Devices, and Active Workers without fixed limits."""

    def __init__(
        self,
        inventory: DeviceInventory | None = None,
        mock_backend: MockDiscoveryBackend | None = None,
        provisioner: CompositeProvisioner | None = None,
        bootstrap_poll_interval: float = 2.0,
    ):
        self.mock_backend = mock_backend or MockDiscoveryBackend()
        if inventory is None:
            inventory = DeviceInventory([AdbDiscoveryBackend(), self.mock_backend])
        self.inventory = inventory
        self.provisioner = provisioner or CompositeProvisioner()
        self.bootstrap_poll_interval = bootstrap_poll_interval
        self._lock = threading.RLock()

        # Three distinct groups + explicit exclusions
        self._selected_ids: set[str] = set()
        self._excluded_ids: set[str] = set()
        self._active_workers: dict[str, WorkerState] = {}
        self._rejected: dict[str, list[str]] = {}
        self._provisions: dict[str, WorkerProvisionState] = {}
        self._bootstrap_threads: dict[str, threading.Event] = {}

        # Cluster configuration & execution state
        self.model_name: str = "qwen3-1.7b"
        self.model_path_override: str | None = None
        self.context: int = 1024
        self.plan: DistributionPlan | None = None
        self.inference_active: bool = False
        self.live_redistribution_supported: bool = False
        self.last_event: str | None = None

        # Track per-device resource isolation (for verification & auditing)
        self.staged_models: dict[str, str] = {}
        self.executed_tasks: dict[str, int] = {}

    def _stop_bootstrap_poller_locked(self, device_id: str) -> None:
        stop_ev = self._bootstrap_threads.pop(device_id, None)
        if stop_ev is not None:
            stop_ev.set()

    def _start_bootstrap_poller_locked(self, device: DeviceInfo, alloc: WorkerAllocation) -> None:
        self._stop_bootstrap_poller_locked(device.device_id)
        stop_ev = threading.Event()
        self._bootstrap_threads[device.device_id] = stop_ev

        def _poll():
            if not device.simulated:
                with self._lock:
                    prov = self._provisions.get(device.device_id)
                    if (
                        not prov
                        or prov.stage != ProvisioningStage.AWAITING_BOOTSTRAP
                        or prov.local_port is None
                    ):
                        self._bootstrap_threads.pop(device.device_id, None)
                        return
                    local_port = prov.local_port
                    cmd = prov.bootstrap_command or "bash /sdcard/Download/junkyard/bootstrap.sh"

                def _on_stage(st: WorkerProvisionState) -> None:
                    with self._lock:
                        self._provisions[device.device_id] = st

                def _sleep_cancelable(seconds: float) -> None:
                    stop_ev.wait(seconds)

                final_state = self.provisioner.adb.attempt_bootstrap_injection(
                    device.device_id,
                    cmd,
                    local_port,
                    sleep_fn=_sleep_cancelable,
                    on_stage_change=_on_stage,
                )
                with self._lock:
                    self._provisions[device.device_id] = final_state
                    if final_state.stage == ProvisioningStage.READY:
                        self._promote_worker_locked(device, alloc, final_state)
                        self.last_event = (
                            f"Bootstrap completed for {device.label} ({device.device_id})."
                        )
                    elif final_state.stage == ProvisioningStage.BOOTSTRAP_FAILED:
                        self.last_event = final_state.error
                    self._bootstrap_threads.pop(device.device_id, None)
                return

            last_msg = "Health check did not pass"
            for _attempt in range(1, BOOTSTRAP_MAX_ATTEMPTS + 1):
                stop_ev.wait(self.bootstrap_poll_interval)
                if stop_ev.is_set():
                    return
                with self._lock:
                    prov = self._provisions.get(device.device_id)
                    if (
                        not prov
                        or prov.stage != ProvisioningStage.AWAITING_BOOTSTRAP
                        or prov.local_port is None
                    ):
                        self._bootstrap_threads.pop(device.device_id, None)
                        return
                    local_port = prov.local_port
                ok, msg = self.provisioner.health_check(
                    device.device_id, local_port, simulated=device.simulated
                )
                if ok:
                    with self._lock:
                        prov = self._provisions.get(device.device_id)
                        if prov and prov.stage == ProvisioningStage.AWAITING_BOOTSTRAP:
                            prov.stage = ProvisioningStage.READY
                            prov.message = f"Worker ready at {prov.base_url}"
                            prov.updated_at = time.time()
                            self._promote_worker_locked(device, alloc, prov)
                            self.last_event = (
                                f"Bootstrap completed for {device.label} ({device.device_id})."
                            )
                        self._bootstrap_threads.pop(device.device_id, None)
                    return
                last_msg = msg

            with self._lock:
                prov = self._provisions.get(device.device_id)
                if prov and prov.stage == ProvisioningStage.AWAITING_BOOTSTRAP:
                    cmd = prov.bootstrap_command or "bash /sdcard/Download/junkyard/bootstrap.sh"
                    reason = (
                        f"Bootstrap command failed after {BOOTSTRAP_MAX_ATTEMPTS} attempts "
                        f"({last_msg}). Run manually in Termux: {cmd}"
                    )
                    prov.stage = ProvisioningStage.BOOTSTRAP_FAILED
                    prov.message = reason
                    prov.error = reason
                    prov.updated_at = time.time()
                    self.last_event = reason
                self._bootstrap_threads.pop(device.device_id, None)

        t = threading.Thread(target=_poll, daemon=True)
        t.start()

    def refresh(self) -> dict:
        """Refresh discovery inventory and reconcile any disconnected active workers."""
        teardown_ids: list[str] = []
        with self._lock:
            report = self.inventory.refresh()
            available_ids = {d.device_id for d in report["devices"]}

            disconnected = [
                wid
                for wid in set(self._active_workers) | set(self._provisions)
                if wid not in available_ids
            ]
            for wid in disconnected:
                self._stop_bootstrap_poller_locked(wid)
                was_active = wid in self._active_workers
                self._active_workers.pop(wid, None)
                self._provisions.pop(wid, None)
                self.staged_models.pop(wid, None)
                teardown_ids.append(wid)
                if was_active:
                    self.last_event = (
                        f"Device {wid} disconnected during cluster operation and was removed."
                    )

            if disconnected and self._active_workers:
                self._rebuild_active_plan_locked()
            elif disconnected and not self._active_workers:
                self.plan = None

        for wid in teardown_ids:
            self.provisioner.teardown_worker(wid)

        return report

    def available_devices(self) -> list[DeviceInfo]:
        with self._lock:
            return self.inventory.list_devices()

    def selected_devices(self) -> list[DeviceInfo]:
        with self._lock:
            return [
                d
                for d in self.inventory.list_devices()
                if d.device_id in self._selected_ids and d.device_id not in self._excluded_ids
            ]

    def active_workers(self) -> list[WorkerState]:
        with self._lock:
            return [self._active_workers[k] for k in sorted(self._active_workers)]

    def select(self, device_id: str) -> None:
        with self._lock:
            if not self.inventory.get(device_id):
                raise EdgeError(f"Unknown device: {device_id}")
            self._excluded_ids.discard(device_id)
            self._selected_ids.add(device_id)

    def deselect(self, device_id: str) -> None:
        with self._lock:
            self._selected_ids.discard(device_id)

    def set_selection(self, device_ids: list[str]) -> None:
        with self._lock:
            available = {d.device_id for d in self.inventory.list_devices()}
            unknown = [did for did in device_ids if did not in available]
            if unknown:
                raise EdgeError(f"Unknown device(s): {', '.join(unknown)}")
            self._selected_ids = set(device_ids) - self._excluded_ids

    def select_all(self) -> list[str]:
        with self._lock:
            self._selected_ids = {
                d.device_id
                for d in self.inventory.list_devices()
                if d.device_id not in self._excluded_ids and d.authorized and d.status == "online"
            }
            return sorted(self._selected_ids)

    def deselect_all(self) -> None:
        with self._lock:
            self._selected_ids.clear()

    def select_none(self) -> None:
        self.deselect_all()

    def exclude(self, device_id: str) -> None:
        with self._lock:
            self._excluded_ids.add(device_id)
            self._selected_ids.discard(device_id)

    def include(self, device_id: str) -> None:
        with self._lock:
            self._excluded_ids.discard(device_id)

    def auto_select(self, model_name: str | None = None, context: int | None = None) -> list[str]:
        """Automatically select compatible devices based on hardware capabilities."""
        with self._lock:
            target_model = model_name or self.model_name
            target_ctx = context or self.context
            profile = self._resolve_profile_locked(
                target_model, self.model_path_override, target_ctx
            )
            chosen: list[str] = []
            for dev in self.inventory.list_devices():
                if dev.device_id in self._excluded_ids:
                    continue
                ok, _ = check_compatibility(dev, profile, target_ctx)
                if ok:
                    chosen.append(dev.device_id)
            self._selected_ids = set(chosen)
            return chosen

    def _require_safe_reconfig_locked(self, stop_inference: bool, action: str) -> None:
        if self.inference_active and not self.live_redistribution_supported:
            if not stop_inference:
                raise EdgeError(
                    f"Cannot {action} while inference is active: backend does not support "
                    "live redistribution. Stop inference first or pass stop_inference=True."
                )
            self.inference_active = False
            self.last_event = f"Stopped active inference safely before {action}."

    def _resolve_profile_locked(
        self,
        model_name: str | None = None,
        model_path: str | None = None,
        context: int | None = None,
    ) -> dict:
        return resolve_model_profile(
            model_name=model_name or self.model_name,
            model_path=model_path if model_path is not None else self.model_path_override,
            context=context if context is not None else self.context,
        )

    def _rebuild_active_plan_locked(self) -> DistributionPlan:
        profile = self._resolve_profile_locked()
        active_devs = [
            dev
            for dev in self.inventory.list_devices()
            if dev.device_id in self._active_workers
            and self._active_workers[dev.device_id].status == "running"
        ]
        plan = schedule_cluster(active_devs, profile, self.context, self.model_name)
        alloc_map: dict[str, WorkerAllocation] = {a.device_id: a for a in plan.allocations}
        for wid, worker in self._active_workers.items():
            if wid in alloc_map:
                worker.partition_ratio = alloc_map[wid].partition_ratio
                worker.allocated_ram_mb = alloc_map[wid].allocated_ram_mb
        self.plan = plan
        return plan

    def _model_spec(self, profile: dict, model_id: str, model_path: str | None) -> dict:
        custom_path = model_path or self.model_path_override
        resolved = custom_path or str(default_model_path(profile))
        return {
            "id": model_id,
            "path": resolved,
            "sha256": None if custom_path else profile.get("sha256"),
            "filename": profile.get("filename"),
        }

    def _promote_worker_locked(
        self,
        dev: DeviceInfo,
        alloc: WorkerAllocation,
        prov: WorkerProvisionState,
    ) -> None:
        self._active_workers[dev.device_id] = WorkerState(
            device_id=dev.device_id,
            label=dev.label,
            status="running",
            partition_ratio=alloc.partition_ratio,
            allocated_ram_mb=alloc.allocated_ram_mb,
            simulated=dev.simulated,
            staged_model=self.model_name,
            local_port=prov.local_port,
            base_url=prov.base_url,
            execution_mode=prov.execution_mode,
        )
        self.staged_models[dev.device_id] = self.model_name

    def _provision_batch(
        self,
        targets: list[tuple[DeviceInfo, WorkerAllocation]],
        model_spec: dict,
    ) -> None:
        if not targets:
            return

        def _on_stage(state: WorkerProvisionState) -> None:
            with self._lock:
                self._provisions[state.serial] = state

        def _run_one(item: tuple[DeviceInfo, WorkerAllocation]):
            dev, alloc = item
            plan_entry = {
                "device_id": dev.device_id,
                "partition_ratio": alloc.partition_ratio,
                "allocated_ram_mb": alloc.allocated_ram_mb,
                "threads": 4,
                "context_size": self.context,
                "model_id": self.model_name,
            }
            state = self.provisioner.provision_worker(dev, plan_entry, model_spec, _on_stage)
            with self._lock:
                self._provisions[dev.device_id] = state
                if state.stage == ProvisioningStage.READY:
                    self._promote_worker_locked(dev, alloc, state)
                elif state.stage == ProvisioningStage.AWAITING_BOOTSTRAP:
                    self._start_bootstrap_poller_locked(dev, alloc)

        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            list(pool.map(_run_one, targets))

        with self._lock:
            ready_count = len(self._active_workers)
            rej_count = len(self._rejected)
            self.last_event = (
                f"Formed cluster with {ready_count} active worker(s) "
                f"({rej_count} selected rejected)."
            )

    def form_cluster(
        self,
        model_name: str | None = None,
        context: int | None = None,
        stop_inference: bool = False,
        model_path: str | None = None,
        model_id: str | None = None,
        async_provision: bool = False,
    ) -> dict:
        """Form an active cluster using ONLY selected and compatible devices."""
        teardown_ids: list[str] = []
        with self._lock:
            self._require_safe_reconfig_locked(stop_inference, "reconfigure cluster")
            target_model = model_id or model_name
            if target_model:
                self.model_name = target_model
            if model_path is not None:
                self.model_path_override = model_path
            if context is not None:
                self.context = context
            profile = self._resolve_profile_locked()
            spec = self._model_spec(profile, self.model_name, model_path)

            selected = self.selected_devices()
            eligible: list[DeviceInfo] = []
            rejected: dict[str, list[str]] = {}

            for dev in selected:
                ok, reasons = check_compatibility(dev, profile, self.context)
                if ok:
                    eligible.append(dev)
                else:
                    rejected[dev.device_id] = reasons

            self._rejected = rejected
            eligible_ids = {d.device_id for d in eligible}

            # Tear down any previously active workers that are no longer selected/eligible.
            for did in list(self._active_workers):
                self._stop_bootstrap_poller_locked(did)
                if did not in eligible_ids:
                    teardown_ids.append(did)
                self.staged_models.pop(did, None)
            for did in list(self._provisions):
                if did not in eligible_ids:
                    self._provisions.pop(did, None)

            self._active_workers.clear()
            plan = schedule_cluster(eligible, profile, self.context, self.model_name)
            self.plan = plan

            dev_map = {d.device_id: d for d in eligible}
            targets = [
                (dev_map[alloc.device_id], alloc)
                for alloc in plan.allocations
                if alloc.device_id in dev_map
            ]
            for dev, _ in targets:
                self._provisions[dev.device_id] = WorkerProvisionState(
                    serial=dev.device_id,
                    simulated=dev.simulated,
                    stage=ProvisioningStage.PENDING,
                    model_id=self.model_name,
                    context_size=self.context,
                    message="Queued for provisioning",
                )

        for did in teardown_ids:
            self.provisioner.teardown_worker(did)

        if async_provision and targets:
            with self._lock:
                self.last_event = f"Provisioning {len(targets)} selected worker(s)..."
            threading.Thread(
                target=self._provision_batch, args=(targets, spec), daemon=True
            ).start()
        else:
            self._provision_batch(targets, spec)

        return self.snapshot()

    def add_worker(self, device_id: str, stop_inference: bool = False) -> dict:
        with self._lock:
            self._require_safe_reconfig_locked(stop_inference, f"add worker {device_id}")
            dev = self.inventory.get(device_id)
            if not dev:
                raise EdgeError(f"Unknown device: {device_id}")
            if device_id in self._excluded_ids:
                raise EdgeError(f"Device {device_id} is excluded; include it first.")
            profile = self._resolve_profile_locked()
            ok, reasons = check_compatibility(dev, profile, self.context)
            if not ok:
                self._rejected[device_id] = reasons
                raise EdgeError("; ".join(reasons))

            self._selected_ids.add(device_id)
            self._rejected.pop(device_id, None)
            spec = self._model_spec(profile, self.model_name, self.model_path_override)

        plan_entry = {
            "device_id": device_id,
            "threads": 4,
            "context_size": self.context,
            "model_id": self.model_name,
        }
        state = self.provisioner.provision_worker(dev, plan_entry, spec)
        with self._lock:
            self._provisions[device_id] = state
            if state.stage == ProvisioningStage.FAILED:
                raise EdgeError(state.error or f"Failed to provision {device_id}")
            if state.stage == ProvisioningStage.READY:
                alloc = WorkerAllocation(
                    device_id=device_id,
                    label=dev.label,
                    partition_ratio=0.0,
                    allocated_ram_mb=0,
                    estimated_prefill_tps=0.0,
                    estimated_decode_tps=0.0,
                    bandwidth_mbps=float(dev.bandwidth_mbps or 320.0),
                    cpu_score=float(dev.cpu_score or 40.0),
                    simulated=dev.simulated,
                )
                self._promote_worker_locked(dev, alloc, state)
                self._rebuild_active_plan_locked()
            self.last_event = f"Added worker {dev.label} ({device_id}) to cluster."
            return self.snapshot()

    def remove_worker(self, device_id: str, stop_inference: bool = False) -> dict:
        with self._lock:
            self._require_safe_reconfig_locked(stop_inference, f"remove worker {device_id}")
            if device_id not in self._active_workers:
                raise EdgeError(f"Worker {device_id} is not active in the cluster.")
            self._stop_bootstrap_poller_locked(device_id)
            self._active_workers.pop(device_id)
            self._provisions.pop(device_id, None)
            self._selected_ids.discard(device_id)
            self.staged_models.pop(device_id, None)
            if self._active_workers:
                self._rebuild_active_plan_locked()
            else:
                self.plan = None
        self.provisioner.teardown_worker(device_id)
        with self._lock:
            self.last_event = f"Removed worker {device_id} from cluster."
            return self.snapshot()

    def stop_worker(self, device_id: str) -> dict:
        with self._lock:
            worker = self._active_workers.get(device_id)
            if not worker:
                raise EdgeError(f"Worker {device_id} is not in the cluster.")
            worker.status = "stopped"
        state = self.provisioner.stop_worker(device_id)
        with self._lock:
            self._provisions[device_id] = state
            self._rebuild_active_plan_locked()
            self.last_event = f"Stopped worker {worker.label} ({device_id})."
            return self.snapshot()

    def restart_worker(self, device_id: str) -> dict:
        with self._lock:
            worker = self._active_workers.get(device_id)
            if not worker:
                raise EdgeError(f"Worker {device_id} is not in the cluster.")
            dev = self.inventory.get(device_id)
            if not dev or dev.status != "online" or not dev.authorized:
                raise EdgeError(f"Cannot restart {device_id}: device is not online/authorized.")
            profile = self._resolve_profile_locked()
            spec = self._model_spec(profile, self.model_name, self.model_path_override)

        plan_entry = {
            "device_id": device_id,
            "threads": 4,
            "context_size": self.context,
            "model_id": self.model_name,
        }
        state = self.provisioner.restart_worker(dev, plan_entry, spec)
        with self._lock:
            self._provisions[device_id] = state
            if state.stage == ProvisioningStage.READY:
                worker.status = "running"
                worker.started_at = time.time()
                worker.local_port = state.local_port
                worker.base_url = state.base_url
            self._rebuild_active_plan_locked()
            self.last_event = f"Restarted worker {worker.label} ({device_id})."
            return self.snapshot()

    def recalculate_plan(
        self,
        model_name: str | None = None,
        context: int | None = None,
        model_path: str | None = None,
    ) -> dict:
        with self._lock:
            if model_name:
                self.model_name = model_name
            if context is not None:
                self.context = context
            if model_path is not None:
                self.model_path_override = model_path or None
            if not self._active_workers:
                profile = self._resolve_profile_locked()
                eligible = [
                    d
                    for d in self.selected_devices()
                    if check_compatibility(d, profile, self.context)[0]
                ]
                self.plan = schedule_cluster(eligible, profile, self.context, self.model_name)
            else:
                self._rebuild_active_plan_locked()
            self.last_event = "Recalculated cluster distribution plan."
            return self.snapshot()

    def rebalance(self, stop_inference: bool = False) -> dict:
        with self._lock:
            self._require_safe_reconfig_locked(stop_inference, "rebalance cluster")
            if not self._active_workers:
                raise EdgeError("No active workers to rebalance.")
            self._rebuild_active_plan_locked()
            self.last_event = "Rebalanced computation across active workers."
            return self.snapshot()

    def teardown_all(self) -> None:
        """Stop all bootstrap pollers and tear down every active/provisioned worker."""
        with self._lock:
            all_ids = list(
                set(self._active_workers) | set(self._provisions) | set(self._bootstrap_threads)
            )
            for did in all_ids:
                self._stop_bootstrap_poller_locked(did)
            self._active_workers.clear()
            self._provisions.clear()
            self.staged_models.clear()
            self.inference_active = False
            self.plan = None
        for did in all_ids:
            try:
                self.provisioner.teardown_worker(did)
            except Exception:
                pass

    def run_simulated_inference(self) -> dict:
        """Record a task execution ONLY on running active workers (never unselected devices)."""
        with self._lock:
            running = [w for w in self._active_workers.values() if w.status == "running"]
            if not running:
                raise EdgeError("No running active workers in cluster.")
            for worker in running:
                worker.tasks_executed += 1
                self.executed_tasks[worker.device_id] = (
                    self.executed_tasks.get(worker.device_id, 0) + 1
                )
            return {
                "workers_used": [w.device_id for w in running],
                "simulated": all(w.simulated for w in running),
            }

    def snapshot(self) -> dict:
        with self._lock:
            available = self.available_devices()
            selected = self.selected_devices()
            workers = self.active_workers()
            profile = self._resolve_profile_locked()

            compat_map = {}
            for dev in available:
                ok, reasons = check_compatibility(dev, profile, self.context)
                compat_map[dev.device_id] = {"eligible": ok, "reasons": reasons}

            any_sim = any(w.simulated for w in workers) or (
                not workers and any(d.simulated for d in available)
            )
            any_real = any(not w.simulated for w in workers) or (
                not workers and any(not d.simulated for d in available)
            )
            if any_sim and not any_real:
                mode = "SIMULATED"
            elif any_real and not any_sim:
                mode = "REAL_DEVICE"
            elif any_sim and any_real:
                mode = "MIXED"
            else:
                mode = "NONE"

            provisions = {k: v.to_dict() for k, v in self._provisions.items()}
            ready_workers = [w for w in workers if w.status == "running"]
            ready_for_chat = len(ready_workers) > 0
            chat_base_url = ready_workers[0].base_url if ready_workers else None

            worker_dicts = []
            for w in workers:
                wd = w.to_dict()
                if w.device_id in provisions:
                    wd["provision"] = provisions[w.device_id]
                worker_dicts.append(wd)

            return {
                "mode": mode,
                "simulated": any_sim,
                "model_name": self.model_name,
                "context": self.context,
                "inference_active": self.inference_active,
                "live_redistribution_supported": self.live_redistribution_supported,
                "last_event": self.last_event,
                "ready_for_chat": ready_for_chat,
                "chat_base_url": chat_base_url,
                "counts": {
                    "available": len(available),
                    "selected": len(selected),
                    "active_workers": len(workers),
                },
                "available_devices": [d.to_dict() for d in available],
                "selected_ids": sorted(self._selected_ids),
                "excluded_ids": sorted(self._excluded_ids),
                "compatibility": compat_map,
                "rejected": dict(self._rejected),
                "provisions": provisions,
                "active_workers": worker_dicts,
                "plan": self.plan.to_dict() if self.plan else None,
            }
