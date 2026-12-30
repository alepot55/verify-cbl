# Benchmarks

| Command | What it measures | Recorded in |
| --- | --- | --- |
| `python -m benchmarks.runner` | 42 COBOL statements against the same ones without `ROUNDED` | `results/pairs.json` |
| `python -m benchmarks.seeded` | Lines of Java with one rounding or precision fault seeded in each | `results/seeded.json` |

`seeded` needs GnuCOBOL and a JDK: every difference it reports is run on both. With `--old DIR` it asks
the same questions to another checkout. The recorded run asked version 0.2.0, commit `25e9ae1`.

`results/benchmark_results.json` and `results/optimized_benchmark_results.json` are the runs of
version 0.1 on the 42 pairs, with inputs from 0.01 to 100. They cannot be repeated from this version.

No Java written by a person or by a language model is among the inputs of either benchmark.
