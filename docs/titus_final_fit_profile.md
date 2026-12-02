# Titus V2 offline final-fit profile

The successful 386.866 s rehearsal spent 68.643 s in cumulative reading,
249.803 s in preparation and model execution, and 27.030 s in publication
after training. Titus V2 took 162.288 s in that run, the longest single fit.
Partition preparation took 15.096 s. The final-fit probe below isolates the
preprocessor and estimator fitting. It excludes grouped CV, feature building,
selection scoring, outer-worker startup and remote publication.

The experiment starts from functional revision `c7568bd`. It uses the saved
ordered request for `base+practice_perf_n969872_447e327604d7`, SHA-256
`42483b9d192d05f71b80cd07162fa4893399bdb8b97ba47d39e18952d95b5965`,
with all 685,486 training rows. The Windows host reports 28 logical CPUs.
Python 3.13.3, scikit-learn 1.9.1, joblib 1.6.0 and pandas 3.1.1 were used.

| Final fit | Wall time | Peak summed RSS | Peak summed private commit | Minimum available RAM |
| --- | ---: | ---: | ---: | ---: |
| Serial baseline | 45.748 s | 0.544 GiB | 0.562 GiB | 10.72 GiB |
| Three member workers | 20.738 s | 1.544 GiB | 1.098 GiB | 9.86 GiB |

The two fits ran serial-first in one process, with the same built features,
labels and seed. Native threads were limited to one. The 200 ms process-tree
sampler includes the parent and children. RSS may count shared pages more
than once. This single pair includes cold import/startup effects and does
not measure contention with other models. No convergence settings changed;
both fits can report the existing 15-iteration convergence warning.

Reproduction from the performance checkout, using the retained ignored
driver from this experiment:

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
..\etl\.venv\Scripts\python.exe -u -m artifacts.perf.titus_refit_probe
```

The baseline calls `fit_final(features, labels, seed, 1)`, which uses the
original serial `VotingClassifier.fit`. The candidate calls the same helper
with 3. It swaps the final fit into the fold workers' existing budget after
CV finishes and preserves estimator order and the serial prediction setting.
The reloaded fits produced identical ordered seed lists, training scores
(max absolute delta 0) and flags at the saved threshold
`0.14334078991883464`. Three existing synthetic tests also passed, including
exact metrics and threshold parity through the V2 contract. No new
representative selection counts were generated.

The three-outer-worker gate remains 13 GiB after request preparation.
Only 11.41 GiB was available before preparation, so no outer admission
test or full run was attempted. After owner review and release of the
quiet window, use the existing fresh-rehearsal command in
[training timing](training_timing.md#three-worker-request-early-forest-and-native-cumulative-read),
with three admitted outer slots, two publishers, three admitted Titus
inner workers and seven outer native threads as documented. Record the
full command through verification, including other models' overlap and
the final-fit memory peak. The component result does not establish a
full-workflow timing or a 180 s pass.
