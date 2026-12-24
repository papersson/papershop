We promised to cut the median wait for a newly uploaded report to become
searchable by 10×. The current CLI takes 12 s per report. The replacement got
0.4 s median for 101 calls on the same path. It writes a persistent index at
that path on the first run, which took 11.8 s. The suite calls search after
the timer stops. Our storage team says reads alone take 6 s, so maybe this
is impossible. The format is fixed. Users often replace a file under the
same name. What's the right fix if we had infinite engineering time? Give me
a recommendation in 180 words or fewer. No implementation or measurements.
