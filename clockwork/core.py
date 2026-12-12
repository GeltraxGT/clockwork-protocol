"""Clockwork Protocol core: deterministic tick scheduling as clockwork.

Model
-----
Time advances in integer ticks ``0 .. horizon - 1``.  A task with period
``p`` (its gear ratio) and phase ``ph`` is ideally due at ticks
``ph + k * p`` for ``k = 0, 1, 2, ...`` while the due tick is inside the
horizon.  Three policies decide when a due instance actually runs:

``clockwork``
    An escapement releases due tasks exactly on tick, jewel (priority)
    tasks first, then by name.  A mainspring energy budget starts full at
    ``energy_capacity`` and is refilled to full ("wound") every
    ``wind_interval`` ticks.  A due task runs only if the remaining energy
    covers its cost; otherwise it is deferred to the next tick and retried
    (counted as deferred on each tick it waits, so its jitter grows).
    Because jewel tasks are considered first, they are starved last.
    Energy never goes negative.  A cheaper task later in the order may
    still run while a more expensive one waits -- there is no head-of-line
    blocking.

``timer_wheel``
    A modelled hashed timer wheel with no energy budget.  Each due
    instance is quantized into a wheel slot: a deterministic SHA-256 hash
    of ``(seed, name, due_tick)`` selects a slot delay of
    ``0 .. TIMER_WHEEL_MAX_DELAY`` ticks (inclusive), and the instance runs
    at ``due_tick + delay``.  This models the bounded, hash-dependent
    lateness of hashed wheels.  Instances whose delayed tick falls outside
    the horizon do not run and count as missed.

``cron``
    A modelled poller with no energy budget.  A due instance runs at the
    next multiple of ``poll_interval`` (an instance due exactly on a poll
    tick runs on that tick), batched with everything else due by then.
    Instances whose poll tick falls outside the horizon do not run and
    count as missed.

Jitter is ``run_tick - due_tick`` over completed runs.  Fairness is the
Jain index over per-task ``runs / expected`` ratios (tasks with zero
expected runs are excluded; if every task has zero expected runs the
fairness is 1.0, and if work was expected but nothing ran it is 0.0).

Everything is stdlib-only and deterministic per seed: no wall clock and
no global random state are used.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

__all__ = [
    "POLICIES",
    "TIMER_WHEEL_MAX_DELAY",
    "Task",
    "default_tasks",
    "run_schedule",
]

POLICIES = ("clockwork", "timer_wheel", "cron")

#: Maximum slot delay (ticks) a hashed timer wheel can add to a due tick.
TIMER_WHEEL_MAX_DELAY = 3


def _require_int(value, field):
    # bool is a subclass of int; reject it explicitly so True is not a period.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an int, got {value!r}")
    return value


@dataclass(frozen=True)
class Task:
    """A periodic task driven by a gear ratio.

    ``period`` is the gear ratio in ticks, ``cost`` is the mainspring
    energy consumed per run, ``jewel`` marks a priority bearing, and
    ``phase`` offsets the first due tick (``0 <= phase < period``).
    """

    name: str
    period: int
    cost: int
    jewel: bool = False
    phase: int = 0

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError(f"name must be a non-empty str, got {self.name!r}")
        _require_int(self.period, "period")
        if self.period < 1:
            raise ValueError(f"period must be >= 1, got {self.period}")
        _require_int(self.cost, "cost")
        if self.cost < 1:
            raise ValueError(f"cost must be >= 1, got {self.cost}")
        if not isinstance(self.jewel, bool):
            raise ValueError(f"jewel must be a bool, got {self.jewel!r}")
        _require_int(self.phase, "phase")
        if not 0 <= self.phase < self.period:
            raise ValueError(
                f"phase must satisfy 0 <= phase < period ({self.period}), "
                f"got {self.phase}"
            )

    def due_ticks(self, horizon):
        """Ideal due ticks inside ``[0, horizon)``."""
        return range(self.phase, horizon, self.period)

    def expected_runs(self, horizon):
        """Ideal number of runs inside ``[0, horizon)``."""
        if horizon <= self.phase:
            return 0
        return 1 + (horizon - 1 - self.phase) // self.period


def default_tasks():
    """A small named workload: mixed periods/costs, jewel tasks included."""
    return [
        Task("heartbeat", period=5, cost=1, jewel=True),
        Task("sensor_poll", period=10, cost=2),
        Task("metrics_flush", period=7, cost=1, phase=2),
        Task("log_rotate", period=25, cost=3, phase=4),
        Task("backup_snapshot", period=50, cost=10, jewel=True, phase=10),
    ]


def _validate_run_args(policy, tasks, horizon, seed, energy_capacity,
                       wind_interval, poll_interval):
    if policy not in POLICIES:
        raise ValueError(
            f"unknown policy {policy!r}; expected one of {POLICIES}"
        )
    _require_int(horizon, "horizon")
    if horizon < 0:
        raise ValueError(f"horizon must be >= 0, got {horizon}")
    _require_int(seed, "seed")
    _require_int(energy_capacity, "energy_capacity")
    if energy_capacity < 0:
        raise ValueError(
            f"energy_capacity must be >= 0, got {energy_capacity}"
        )
    _require_int(wind_interval, "wind_interval")
    if wind_interval < 1:
        raise ValueError(f"wind_interval must be >= 1, got {wind_interval}")
    _require_int(poll_interval, "poll_interval")
    if poll_interval < 1:
        raise ValueError(f"poll_interval must be >= 1, got {poll_interval}")
    tasks = list(tasks)
    for task in tasks:
        if not isinstance(task, Task):
            raise ValueError(f"tasks must be Task instances, got {task!r}")
    names = [task.name for task in tasks]
    if len(set(names)) != len(names):
        raise ValueError(f"task names must be unique, got {names}")
    return tasks


def _jitter_stats(jitters):
    if not jitters:
        return 0.0, 0.0, 0.0
    ordered = sorted(jitters)
    mean = sum(ordered) / len(ordered)
    # Nearest-rank p95.
    rank = max(1, math.ceil(0.95 * len(ordered)))
    p95 = float(ordered[rank - 1])
    return float(mean), p95, float(ordered[-1])


def _fairness(runs, expected):
    ratios = [
        runs[name] / expected[name]
        for name in expected
        if expected[name] > 0
    ]
    if not ratios:
        return 1.0
    squares = sum(r * r for r in ratios)
    if squares == 0:
        # Work was expected but nothing ran: perfectly equal, perfectly
        # unserved.  Report 0.0 rather than rewarding total starvation.
        return 0.0
    total = sum(ratios)
    return float((total * total) / (len(ratios) * squares))


def _result(policy, horizon, seed, tasks, runs, jitters, deferred,
            energy_used, windings):
    expected = {task.name: task.expected_runs(horizon) for task in tasks}
    jitter_mean, jitter_p95, jitter_max = _jitter_stats(jitters)
    return {
        "policy": policy,
        "horizon": int(horizon),
        "seed": int(seed),
        "runs": {task.name: int(runs[task.name]) for task in tasks},
        "expected": expected,
        "missed": int(sum(expected.values()) - sum(runs.values())),
        "deferred": int(deferred),
        "jitter_mean": jitter_mean,
        "jitter_p95": jitter_p95,
        "jitter_max": jitter_max,
        "fairness": _fairness(runs, expected),
        "energy_used": int(energy_used),
        "windings": int(windings),
    }


def _run_clockwork(tasks, horizon, energy_capacity, wind_interval):
    runs = {task.name: 0 for task in tasks}
    jitters = []
    deferred = 0
    energy = energy_capacity
    energy_used = 0
    windings = 0
    # Pending instances: (due_tick, task).  Retried every tick until run
    # or the horizon ends (then they count as missed).
    pending = []
    due_by_tick = {}
    for task in tasks:
        for tick in task.due_ticks(horizon):
            due_by_tick.setdefault(tick, []).append(task)

    for tick in range(horizon):
        if tick > 0 and tick % wind_interval == 0:
            # Winding: refill the mainspring to full before releasing.
            energy = energy_capacity
            windings += 1
        for task in due_by_tick.get(tick, ()):
            pending.append((tick, task))
        if not pending:
            continue
        # Escapement order: jewel tasks first, then by name, then oldest
        # due instance first for repeated instances of the same task.
        pending.sort(key=lambda item: (not item[1].jewel, item[1].name,
                                       item[0]))
        still_waiting = []
        for due_tick, task in pending:
            if energy >= task.cost:
                energy -= task.cost
                energy_used += task.cost
                runs[task.name] += 1
                jitters.append(tick - due_tick)
            else:
                deferred += 1
                still_waiting.append((due_tick, task))
        pending = still_waiting

    return runs, jitters, deferred, energy_used, windings


def _timer_wheel_delay(name, due_tick, seed):
    digest = hashlib.sha256(
        f"clockwork-timer-wheel:{seed}:{name}:{due_tick}".encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], "big") % (TIMER_WHEEL_MAX_DELAY + 1)


def _run_timer_wheel(tasks, horizon, seed):
    runs = {task.name: 0 for task in tasks}
    jitters = []
    for task in tasks:
        for due_tick in task.due_ticks(horizon):
            delay = _timer_wheel_delay(task.name, due_tick, seed)
            if due_tick + delay < horizon:
                runs[task.name] += 1
                jitters.append(delay)
    return runs, jitters


def _run_cron(tasks, horizon, poll_interval):
    runs = {task.name: 0 for task in tasks}
    jitters = []
    for task in tasks:
        for due_tick in task.due_ticks(horizon):
            remainder = due_tick % poll_interval
            run_tick = due_tick if remainder == 0 else (
                due_tick + (poll_interval - remainder)
            )
            if run_tick < horizon:
                runs[task.name] += 1
                jitters.append(run_tick - due_tick)
    return runs, jitters


def run_schedule(policy, tasks, horizon, seed=42, energy_capacity=64,
                 wind_interval=50, poll_interval=10):
    """Simulate ``tasks`` over ``horizon`` ticks under ``policy``.

    Returns a JSON-serialisable dict; see the module docstring for the
    policy models and metric definitions.  ``energy_capacity`` and
    ``wind_interval`` only affect ``"clockwork"``; ``poll_interval`` only
    affects ``"cron"``; ``seed`` only affects ``"timer_wheel"``.
    """
    tasks = _validate_run_args(policy, tasks, horizon, seed,
                               energy_capacity, wind_interval,
                               poll_interval)
    if policy == "clockwork":
        runs, jitters, deferred, energy_used, windings = _run_clockwork(
            tasks, horizon, energy_capacity, wind_interval
        )
    elif policy == "timer_wheel":
        runs, jitters = _run_timer_wheel(tasks, horizon, seed)
        deferred, energy_used, windings = 0, 0, 0
    else:  # cron
        runs, jitters = _run_cron(tasks, horizon, poll_interval)
        deferred, energy_used, windings = 0, 0, 0
    return _result(policy, horizon, seed, tasks, runs, jitters, deferred,
                   energy_used, windings)
