# The napkin

Before profiling, before the verifier, work out from first principles the best that could possibly
be done, and show it to the user. It is the most interesting thing the run produces for a reader: in
a minute it says whether the dare is easy, hard or impossible, and why. Write it for someone smart
who has not seen the code.

## How to work it out

1. Measure today under the conditions of real use, and say which: cold or warm cache, local disk
   or network share, how many cores. A nightly job over a shared drive is cold and over the network.
   If real use cannot be reproduced here, measure what you can and scale the row that changes (a
   network link instead of local disk) in one line.
2. Say what the work is, stripped of how the code does it today: "read 2.5 MB, split 60,000 lines
   into 5 fields, count unique users per endpoint, sort 8 lists of latencies". The floor belongs to
   the work, not to the current implementation.
3. List the costs the work cannot avoid: bytes that must move, operations that must run, round
   trips that must happen, a process that must start. Use the cheat sheet below for each rate.
4. Measure the one or two rates that decide the answer on this machine instead of trusting the
   sheet: a hash's speed with `openssl speed` or a one-line loop, startup with `time` on an empty
   program, disk with `dd`. Mark measured numbers as measured.
5. Add them up, rounding to one or two significant figures. That is the floor. The ceiling is
   today divided by the floor.
6. Ask which decisions would move the floor itself: keeping results from the last run, a compiled
   binary instead of an interpreter, a different hash or format, work moved to another step. These
   are the user's to make. Give the floor for the one or two that matter most as extra rows on the
   number line ("floor, reusing last night"), so the verdict can say what it would take.
7. Notice what can and cannot overlap or run in parallel: independent files can, a hash chain cannot.
   Say which costs parallelism removes and which it does not.

For targets that are not time, the same question applies: what is the least this could be? For
size, count the features the code must keep and what each needs at minimum. For a build, the files
that actually change and the link. For a rewrite, the size of the code and the rate one agent with
reviewers ports and verifies it.

## How to show it

Five parts, in this order, in the chat (and saved to `.dare/napkin.md`):

1. **One sentence on what the work is**, stripped of today's code.
2. **A small table of the unavoidable costs**: the work in plain words, how much, at what rate,
   how long. Round everything. Mark each rate as measured or as a ballpark.
3. **The number line**, drawn by `scripts/numberline.py` with today first, then the target, the
   floor, a row for each decision that would move the floor, and, at the end of the run, the
   achieved number. It shows on a log scale how far today is
   from the floor and whether the target fits.
4. **The verdict in one sentence**: possible with room to spare, possible only just, or impossible,
   with the one cost that decides it.
5. **The surprise**, if there is one: where today's time must be going if it is far from the floor
   ("today is 140x above the floor, so almost all of today's 8.5 seconds is work the problem does
   not need"), or the single cost that dominates the floor.

Keep it to about twenty lines, plus at most one line on the conditions measured (cold, local disk,
40 cores) when they differ from real use. Plain words over jargon: "start Python" rather than "interpreter
initialization". No precision you do not have: "~60 ms", not "61.37 ms".

### Example

What the work is: read a 2.5 MB log, split its 60,000 lines into fields, and count users and
latencies per endpoint.

| The work that cannot be skipped | How much | At what rate | Time |
|---|---|---|---|
| Start Python | once | measured | 32 ms |
| Read the file from memory | 2.5 MB | ~5 GB/s | 0.5 ms |
| Split lines into fields | 300,000 fields | ~50 ns each in Python | 15 ms |
| Turn text into numbers | 180,000 | ~80 ns each | 14 ms |
| Floor | | | ~60 ms |

```
                 10 ms    100 ms      1 s      10 s
                   ├─────────┼─────────┼─────────┤
today    8.5 s                                  ●
target   85 ms              ●                       100x below today
floor   ~60 ms             ●                        142x below today
```

Verdict: 100x is possible, only just: the floor is about 140x below today, and half of the floor is
starting Python, which no change to this program removes.

The surprise: today takes 140 times longer than the work needs, so nearly all of it is avoidable.

At the end of the run, draw the line again with the achieved number added, so the user sees where
the work landed between today and the floor.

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
