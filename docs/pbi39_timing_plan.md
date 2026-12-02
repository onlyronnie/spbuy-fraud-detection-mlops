# PBI-39 timing plan: getting the full ETL under 180 s

Owner Elan · [#52](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/52) · 29 Nov 2026.
Status: **plan and estimates only.** Nothing here is a new measurement or a passing rehearsal.

## 1. Where the time goes today

Measured in Shajesh's fresh practice run `20261129T060518Z-d57d3109` (#361, receipt
`docs/evidence/fresh_inner_budget_rehearsal.json`). Command to verified artifacts took **727.8 s**.

| Stage | Seconds | Note |
| --- | ---: | --- |
| Download, validate, clean, join | 3.7 | already small |
| Transactional load | 32.2 | 20,000 orders |
| Cumulative read | 91.0 | 969,872 rows; 122.4 s in the 08:24 repeat |
| Partition and requests | 14.7 | inside the training stage |
| Training | 273.4 | 2 workers; Titus V2 alone 188.2 s |
| MLflow logging and readback | 320.4 | one model at a time, **after** all training ends |

**142 s is spent before the first model starts.** That leaves 38 s for all eight fits and
eight logs.

## 2. What a better schedule could save (estimate)

`python -m scripts.replay_etl_schedule <receipt>` replays the measured task and logging
times under other schedules. It accepts complete, successful rehearsal receipts.
Failed or incomplete receipts remain diagnostic evidence and cannot supply
successful publication timings.

The **simulated baseline** for the historical receipt is 693.9 s. The observed
run was 727.8 s. The simulator dispatches the longest fit first and omits
runner overhead and resource contention, so the difference does not
calibrate the other estimates.

| Simulation using timings from the historical receipt | Estimated total (s) |
| --- | ---: |
| Longest-first on two training workers, then serial publication | 694 |
| Start each model's publication as its fit finishes, with one publisher | 527 |
| Unconstrained scenario with four publishers | 416 |
| Unconstrained four-publisher scenario with Titus V2 at 60 s and read at 45 s | 300 |
| Same unconstrained assumptions, with three training workers | 254 |

The four-publisher and three-worker rows are unconstrained scenarios.
They assume independent publication and ignore CPU, memory, transfer and
packaging contention. The historical MLflow logger published serially.
The current #361 branch uses separate publisher processes and checks CPU and
memory admission. Its [fresh rehearsal](https://github.com/onlyronnie/ST1519-CA1-SPBuy/blob/b9286a948e34fb89edf16d7c64e1898d6a427fcc/docs/evidence/fresh_three_worker_rehearsal.json)
measured **386.9 s** with two admitted outer slots, two publishers, three Titus
fold workers and eight verified publications. Three requested outer slots
were not admitted. One result above 180 s establishes completion at that
duration and configuration.

## 3. Decisions for demo readiness

1. **Measure against the full 180 s criterion.** Time one command from URL
   download through the database commit, all required fits, and the verified
   MLflow artifacts. Record exit status, effective worker budgets, database
   outcome, and verification for every model.
2. **Retest with verified resource budgets.** Keep publication isolated per
   run and account for CPU and memory used by outer training slots, the Titus
   fold workers and the publisher processes. Use the measured admitted
   settings when interpreting the fresh receipt.
3. **Agree a contingency from repeatable runs.** Repeat the same approved
   practice case with the pinned configuration and verified services. Review
   the stage timings and failure or recovery evidence together. If the runs
   remain over 180 s, record the team's agreed fallback and show the observed
   time and stage breakdown accurately.

## 4. Next steps (Elan)

- [ ] Rerun the replay on each complete, successful receipt after a change lands.
- [ ] Repeat the full timed rehearsal against verified RDS and MLflow services.
- [ ] Record each run, pass or fail, in `docs/demo_checklist.md`.
