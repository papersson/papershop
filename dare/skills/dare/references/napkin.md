# The napkin

For a feasibility question, give the decisive calculation in the reply. For a
quantitative Moonshot show the estimate before profiling or changing the product.
Save it in the ledger's directory and revisit it with the result.

## Find the cost of each assumption

1. Measure today under the conditions of real use. Name the input, hardware,
   concurrency, cache state and the start and end of the wait. If you have only
   supplied numbers, use them as given and say what remains unmeasured.
2. Describe the minimum work in ordinary words. Which bytes must arrive, which
   effects must happen, what must wait for what? Distinguish the user's promises
   from the way today's program delivers them. A process launch may be necessary
   for the current CLI while the job itself requires no new process.
3. Label the evidence for each rate. Measure the one or two that dominate the
   estimate when possible. A sample throughput, even the best you've seen, gives
   an estimate for that implementation. A hard capacity limit can establish a
   bound. Use the ballparks below only for initial estimates.
4. Add costs along a chain only where one really must finish before the next
   starts. Take the longest required chain (critical path). Also bound total work
   on each shared resource by its capacity. Take the maximum of these bounds to
   avoid counting the same wait twice. Account for pipeline fill and drain where
   material. Contention can make the result worse.
5. For a positive lower bound, today divided by that bound caps the speedup under
   the stated assumptions. A target below the bound is impossible under those
   conditions. A target above it still needs a feasible design. If all you have
   is an estimate, name the experiment that could beat it.
6. Vary one consequential assumption at a time. Show the difference in time,
   capability or cost and what would be sacrificed. Keep a changed requirement
   separate from improvements under the original contract.

For size or count targets, name what must remain and count it when possible.
A porting rate forecasts effort. It cannot prove the minimum duration of a port.
For a qualitative goal use a concrete comparison with a stated test of judgement.

## Show the finding

Keep the opening short. Give the work, a few rows of costs with their evidence,
a number line for comparable quantities, a verdict and the surprising implication.
Round to one or two significant figures. Use the skill's `scripts/numberline.py`
with `today` first. Keep zero off a logarithmic axis and state it explicitly.
Omit the chart when there are no comparable positive quantities. At the end add
the achieved result on the same scale.

### Example with illustrative measurements

A batch of 120 independent samples must each soak for two seconds before inspection.
All samples start together. Can a 30-second batch finish in one second?

| Work | Evidence | Elapsed |
|---|---|---:|
| Soak all samples | Protocol minimum, concurrent | 2 s |
| Inspect sequentially after soaking | 120 at an observed 100 ms each | ~12 s |
| Soak then inspect with one worker | Estimate for this design | ~14 s |

`python3 scripts/numberline.py today=30s target=1s 'one worker=~14s' 'hold time=2s'`

```
                     1 s      10 s      100 s
                      ├─────────┼─────────┤
today        30 s                    ●
target        1 s     ●                      30x below today
one worker  ~14 s                ●           2.1x below today
hold time     2 s        ●                   15x below today
```

Even free inspection leaves a two-second wait. That caps the gain at 15×.
The one-worker estimate leaves roughly 16 seconds unexplained. Trace the gaps
between samples before buying more inspection stations.

## Ballpark rates

Orders of magnitude for a current server or laptop. They vary by two to ten times between machines;
measure the ones that decide the answer.

| Operation | Rough cost |
|---|---|
| CPU simple operation (compiled code) | ~1 ns |
| Branch mispredict, L2 cache hit | ~3-5 ns |
| Main memory access (cache miss) | ~100 ns |
| Python bytecode operation | ~20-50 ns |
| Python function call, dict insert | ~50-100 ns |
| System call | ~0.1-1 µs |
| Context switch | ~1-5 µs |
| fork() of a small process | ~0.1-1 ms |
| Start a C or Rust binary | ~1 ms |
| Start Python, Node | ~20-60 ms |
| Start a JVM | ~50-200 ms |
| Memory bandwidth, one core | ~10-20 GB/s |
| Memory bandwidth, whole machine | ~50-200 GB/s |
| memcpy | ~10 GB/s per core |
| NVMe sequential read | ~3-7 GB/s |
| SATA SSD sequential read | ~0.5 GB/s |
| Hard disk sequential read; seek | ~0.2 GB/s; ~5-10 ms |
| SSD random 4 KB read | ~20-100 µs |
| fsync on an SSD | ~0.1-10 ms |
| SHA-256 per core, without / with SHA instructions | ~0.3-0.5 / ~1.5-2 GB/s |
| BLAKE3, all cores | several GB/s |
| zstd compress / decompress, per core | ~0.5 / ~1.5 GB/s |
| gzip compress / decompress, per core | ~0.05-0.1 / ~0.3-0.5 GB/s |
| JSON parse, ordinary / SIMD parser | ~0.1-0.5 / ~2-3 GB/s |
| Round trip within a datacenter | ~0.5 ms |
| Round trip across a continent; across an ocean | ~30-80 ms; ~80-150 ms |
| 1 / 10 / 100 Gb Ethernet | ~0.12 / ~1.2 / ~12 GB/s |
