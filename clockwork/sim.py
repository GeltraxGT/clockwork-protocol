"""Simulation facade for the Clockwork Protocol.

Re-exports the core scheduler and adds small helpers for comparing the
three policies over the same workload.  The scheduling rules themselves
live in :mod:`clockwork.core`; this module adds no new semantics.
"""

from __future__ import annotations

from .core import POLICIES, Task, default_tasks, run_schedule

__all__ = ["POLICIES", "Task", "compare_policies", "default_tasks",
           "run_schedule"]


def compare_policies(tasks=None, horizon=200, seed=42, **kwargs):
    """Run every policy over the same workload.

    ``tasks`` defaults to :func:`default_tasks`.  Extra keyword arguments
    (``energy_capacity``, ``wind_interval``, ``poll_interval``) are passed
    through to :func:`run_schedule`.  Returns a dict mapping policy name
    to its result dict, in :data:`POLICIES` order.
    """
    if tasks is None:
        tasks = default_tasks()
    # Materialise once so a one-shot iterable is not exhausted by the
    # first policy.
    tasks = list(tasks)
    return {
        policy: run_schedule(policy, tasks, horizon, seed=seed, **kwargs)
        for policy in POLICIES
    }
