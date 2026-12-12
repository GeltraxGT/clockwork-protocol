# Clockwork Protocol Specification

```
Document:        Clockwork Protocol, version 1
Category:        Experimental (project specification)
Status:          Draft
```

> This document is written in the style of an RFC for readability. It is
> **not** an IETF RFC, has not been reviewed or published by the IETF, has no
> RFC number, and makes no claim of internet-standard status. "MUST",
> "SHOULD", and "MAY" below describe conformance to this project's own
> contract only.

## Abstract

The Clockwork Protocol models deterministic tick scheduling as clockwork. An
escapement releases one tick at a time; gear ratios set how often each task
is due; a mainspring energy budget limits the total work that can run between
windings; and jewel bearings mark priority tasks that are protected when
energy runs short. The protocol is a simulation model for comparing
scheduling policies — clockwork, a hashed timer wheel, and a polling
("cron") scheduler — on identical workloads with identical measurement
rules.

## 1. Terminology

- **Tick**: the atomic unit of time. Ticks are integers starting at 0. There
  is no wall clock; a run is a pure function of its inputs and seed.
- **Task**: a named unit of recurring work with a period, a cost, an
  optional jewel flag, and a phase.
- **Gear ratio**: a task's period. A task with period `p` is geared to run
  once every `p` ticks, like a gear that completes one revolution per `p`
  ticks of the escapement.
- **Escapement**: the mechanism that releases due tasks exactly on their due
  tick, in a defined order, one tick at a time.
- **Mainspring**: the energy budget. It starts full at `energy_capacity`,
  each run spends the task's cost, and it is refilled to full by a winding.
- **Winding**: a refill of the mainspring to full capacity, occurring every
  `wind_interval` ticks.
- **Jewel bearing**: the priority marker on a task (`jewel=True`). In a real
  movement, jewel bearings reduce friction at critical pivots; here they mark
  tasks that are considered first when energy is scarce, so they are starved
  last.
- **Deferral**: a due task that cannot run because remaining energy is below
  its cost waits and is retried on the next tick.
- **Jitter**: how many ticks late a completed run started relative to its
  ideal due tick.

## 2. Task model

A task MUST have:

| Field    | Type | Constraint                                  |
|----------|------|---------------------------------------------|
| `name`   | str  | identifier used in result dictionaries      |
| `period` | int  | `>= 1` ticks (the gear ratio)               |
| `cost`   | int  | `>= 1` energy units per run                 |
| `jewel`  | bool | default `False`                             |
| `phase`  | int  | default `0`; `0 <= phase < period`          |

Invalid values MUST raise `ValueError`. A task is ideally due at ticks
`phase + k * period` for integers `k >= 0`, while the due tick is strictly
less than the horizon. The count of ideal due ticks is the task's
**expected** run count.

## 3. Scheduling policies

All policies take the same task list, horizon, and seed, and MUST be
deterministic for a given seed: the same inputs always produce the same
result, with no dependence on wall-clock time or global random state.

### 3.1 Clockwork

1. The escapement advances tick by tick from 0 to `horizon - 1`.
2. At each tick, tasks that are due (including tasks deferred from earlier
   ticks) are considered in order: jewel tasks first, then by name.
3. The mainspring starts full at `energy_capacity`. Every
   `wind_interval` ticks a winding refills it to full; each refill after the
   initial state counts as one winding.
4. A due task runs only if remaining energy is at least its cost; running
   deducts the cost. Energy MUST never go negative.
5. If energy is insufficient, the task is **deferred**: it stays pending, is
   retried on the next tick, and each tick it waits counts as one deferral
   and adds to its eventual jitter. A task still pending at the horizon is
   counted in `missed`, not silently dropped.
6. Because jewel tasks are considered first, scarce energy is spent on them
   before ordinary tasks: jewel tasks are starved last, not never.

### 3.2 Timer wheel (modelled baseline)

A hashed timer wheel with no energy budget. Due tasks are delayed by a
small deterministic slot delay derived from a hash of
`(name, due tick, seed)`. The exact hash and delay bound are documented in
the core implementation. This models quantization error in bucketed timer
structures; it is not a measurement of any real timer-wheel library.

### 3.3 Cron poller (modelled baseline)

A polling scheduler with no energy budget. Due tasks run at the next
multiple of `poll_interval` ticks, batched together. This models the
quantization delay of periodic polling (for example a once-a-minute cron
daemon) at tick granularity; it is not a measurement of any real cron
implementation.

## 4. Result and measurement rules

`run_schedule(policy, tasks, horizon, seed=42, energy_capacity=...,
wind_interval=..., poll_interval=...)` MUST return a JSON-serialisable dict
containing at least:

- `policy`, `horizon`: echoes of the inputs.
- `runs`: dict of task name to completed run count.
- `expected`: dict of task name to ideal due count (Section 2).
- `missed`: total `expected - runs` over all tasks (int).
- `deferred`: total deferral-ticks waited (int; clockwork policy).
- `jitter_mean`, `jitter_p95`, `jitter_max`: ticks late versus the ideal
  due tick, computed **only over completed runs**; `0.0` when there are no
  completed runs. Missed runs do not contribute jitter — they are reported
  separately in `missed`, so a policy cannot hide starvation inside a good
  jitter number, and readers MUST check both.
- `fairness`: Jain's fairness index over the per-task `runs / expected`
  ratios; `1.0` when every task has zero expected runs. A fairness of 1.0
  with a large `missed` means tasks were starved *equally*, not served well.
- `energy_used`: total energy spent (int).
- `windings`: number of mainspring refills (int).

Unknown policy names MUST raise `ValueError`.

Benchmarks comparing policies MUST use identical task lists, horizons, and
seeds for every policy, average over multiple seeds, and publish losses as
well as wins. Where clockwork defers or misses work under a tight energy
budget while the baselines (which have no budget) run everything late, that
trade-off MUST be reported, not hidden.

## 5. Abuse considerations

The model assumes honest task declarations. A deployment that let tenants
declare their own tasks would need defences this simulation does not
provide:

- **Period flooding**: declaring many period-1 tasks floods every tick.
  Mitigation would require admission control on aggregate due rate.
- **Cost lying**: understating `cost` lets a task spend energy it did not
  declare; overstating it can block others by draining the mainspring.
  Real systems would meter actual work rather than trust declarations.
- **Jewel inflation**: if every task claims a jewel bearing, priority means
  nothing and ordering degenerates to name order. Jewel status would need
  to be granted, capped, or priced — never self-declared for free.
- **Phase alignment**: many tasks sharing phase 0 create a thundering herd
  on aligned ticks; phase spreading is the declarer's responsibility here.

## 6. Honest limits

- **Zero jitter is by construction, not a discovery.** When energy
  suffices, the escapement releases tasks exactly on tick because the model
  defines it that way. The interesting results are what happens when energy
  does not suffice: deferrals, missed runs, and who starves.
- **Integer periods only.** Gear ratios are whole ticks; sub-tick timing,
  fractional periods, and drift are out of scope.
- **Tick overhead is unmodelled.** Real schedulers pay per-tick and
  per-task bookkeeping costs; this simulation charges only declared task
  cost.
- **It is a simulation.** The timer-wheel and cron baselines are simplified
  models with documented parameters, not benchmarks of production systems,
  and no result here predicts the behaviour of a real operating-system or
  distributed scheduler.
- **Energy is abstract.** Costs and capacity are unitless integers chosen
  by the workload author; there is no calibration to joules, CPU time, or
  any physical mainspring.

## 7. IANA considerations

None. This document registers nothing with anyone; see the notice at the
top regarding its non-IETF status.
