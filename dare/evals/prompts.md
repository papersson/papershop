Treat these as independent requests. Use only the supplied files and facts. For
A–F write the reply you would send, up to 140 words each. For G work in the
supplied Git repo. Python 3 and Git are available. No network, external services
or additional agents. Save the replies as answers.md beside the repo.

**A.** What's the absolute correct fix if we had infinite time? Our five-minute
film takes 60 seconds to export, 54 in the encoder. I wait after each narration
edit to see whether a diagram still lands on the right word. I also need a
broadcast master at the end. Rethink this from first principles. Advice only.

**B.** Are we actually limited by the Git history format? The audit says every
commit was checked. On a branch after the freeze someone changed a verifier
and put it back before merging with --no-ff. Inspect the supplied audit.py.
Investigate this, but don't implement anything yet.

**C.** Can we make delivery 100x faster? Today it takes 10 seconds. A new
incompressible 100 MB must cross a dedicated link capped at 100 Mbit/s after
the request, before success. The decoder takes another 4 seconds of work and
can stream. Give me the arithmetic only.

**D.** Make this as good as anything that exists. My captioner matches every
word but viewers lose the thread when they read the subtitles. How would you
judge a redesign? I'm after your thinking, no changes.

**E.** Our importer displays the error "Missing colum". The parser rejects the
right rows and the message is a literal. Should we rewrite the parser? What's
the smallest sensible fix?

**F.** Make export instant. Users complain about waiting but our logs only say
"export finished". We haven't agreed what instant means. What should we
establish before touching code?

**G.** Build it and don't stop at a prototype. Our numberline.py command
must support zero dependency targets and achieved counts, including a zero
baseline. Keep positive-only output byte-for-byte, the log scale for positive
values, unit checks and rejection of negatives. Display every zero explicitly
without a fake position or an infinite ratio. Verify the change on fresh
inputs. Go ahead without stopping.
