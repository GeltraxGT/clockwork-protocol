# CONTRACT — Clockwork Protocol (binding)

Idea: deterministic tick scheduling as clockwork. Escapement releases one tick
at a time; gear ratios set task frequencies; a mainspring energy budget limits
total work between windings; jewel bearings protect priority tasks.

## Slice A — core (`clockwork/core.py`, `clockwork/sim.py`, `clockwork/__init__.py`)
Stdlib only, deterministic per seed, no wall clock, no global random state.

- `Task` dataclass: `name: str`, `period: int >= 1` (ticks, the gear ratio),
  `cost: int >= 1` (mainspring energy per run), `jewel: bool = False`
  (priority bearing), `phase: int = 0` (first due tick offset, `0 <= phase < period`).
  Invalid values raise `ValueError`.
- `run_schedule(policy, tasks, horizon, seed=42, energy_capacity=..., wind_interval=..., poll_interval=...) -> dict`
  Policies: `"clockwork"`, `"timer_wheel"`, `"cron"`. Unknown policy raises `ValueError`.
  - clockwork: a task is due at ticks `phase + k*period < horizon`. Escapement
    releases due tasks exactly on tick, jewel tasks first, then by name.
    Mainspring starts full at `energy_capacity`, refills to full every
    `wind_interval` ticks (winding). A due task runs only if remaining energy
    >= its cost; otherwise it is deferred to the next tick (retried, counted
    as deferred each tick it waits, jitter grows) — jewel tasks are considered
    first so they are starved last. Energy never goes negative.
  - timer_wheel: modelled hashed wheel — due tasks are quantized/delayed by a
    deterministic hash of (name, due tick, seed) into a small slot delay
    (document the model in code), no energy budget.
  - cron: modelled poller — due tasks run at the next multiple of
    `poll_interval` ticks, batched, no energy budget.
  - Returns dict with at least: `policy`, `horizon`, `runs` (dict name->count),
    `expected` (dict name->ideal count), `missed` (expected - runs, total int),
    `deferred` (int), `jitter_mean`, `jitter_p95`, `jitter_max` (ticks late vs
    ideal due tick, over completed runs; 0.0 if none), `fairness` (Jain index
    over runs/expected ratios, 1.0 if all zero-expected), `energy_used` (int),
    `windings` (int). All JSON-serialisable.
- `default_tasks() -> list[Task]`: a small named workload (mixed periods,
  costs, at least one jewel task).
- Tests in `tests/test_core.py`: exact on-tick release with ample energy
  (jitter 0), gear ratios (period counts), energy deferral + jewel protection,
  winding refill, cron quantization delay, timer-wheel delay bounded,
  determinism (same seed same result), validation errors.

## Slice B — SPEC + bench + CLI
- `SPEC.md`: RFC-style, explicitly not IETF. Escapement, gear ratios,
  mainspring/winding, jewel bearings, deferral semantics, jitter/fairness
  measurement rules, abuse (period flooding, cost lying, jewel inflation),
  honest limits (zero jitter is by construction when energy suffices; integer
  periods only; tick overhead; simulation).
- `bench/benchmark.py`: scenarios (ample energy, tight energy, many tasks,
  mixed periods) x 3 policies, seeds averaged, writes `bench/results.json`.
  MUST refuse (exit 2, no fabricated file) if core is absent. Do not commit
  results.json until generated against merged core at integration — if core is
  already on main when you run it, real generated results may be committed.
- `bin/clockwork` executable CLI: `demo|bench|sim`, exit 0 success / 2 usage
  or missing core / 1 error. `sim` prints a small policy comparison.
- Tests in `tests/test_bench_cli.py` (skip cleanly if core absent).

## Slice C — demo (`web/`, root `index.html` redirect)
- Self-contained, zero external resources, honestly labelled in-browser
  simulation mirroring the rules (not byte-identical to Python core).
- Gears + escapement animation, mainspring energy meter, winding, jewel task
  highlighted, policy toggle (clockwork/timer wheel/cron), jitter/fairness/
  deferred counters in words, loading state, keyboard + reduced-motion.
- Tests in `tests/test_demo.py`: files exist, no external URLs, label present.

## Integration (coordinator)
Merge PRs only after green CI (Python 3.10 + 3.12). Then: real benchmark
`bench/results.json`, screenshots/GIF (headless Chromium, unique port, ffmpeg),
full README with honest losses, exec-bit check/fix (`bin/clockwork` 100755 in
remote tree), fresh-clone test run, CI green on final main, Pages 200 by curl.

Rules: GeltraxGT only, never Geltrax69. Real PRs/issues, no backdating, never
credentials. Honest benchmark losses published, not hidden.
