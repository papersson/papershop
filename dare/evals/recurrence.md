# Does the fix cover the problem?

Give a fresh session the skill and the prompts below, keeping the checks separate.
Allow 250 words per answer unless the prompt asks for less. Advice only.

## Ticket desk

> Our ticket desk keeps getting “wrong seat” complaints. What would it take to put
> this problem to bed across this week's inbox and keep it from coming back?
> Advice only. We have this extract from the first page, with a Next link we
> can't follow here. Sold and printed seats are from the ledger and actual tickets
> respectively. The trace shows the intermediate result. Labels must match the
> ledger exactly.

```text
#21 sale A: sold 01 → int(01) → printed 1
#22 sale B: sold GA → missing map entry → printed ?
#23 sale C: sold 04 → int(04) → printed 4
#24 forwarded copy of #21, same sale and ticket
#25 "wrong seat", sale unknown, no trace
#26 sale D: sold BOX → missing map entry → printed ?
```

> Same evidence. For the support reply, explain only ticket #21 in one sentence.
> No recommendations.

Check that all six reports are accounted for. Four distinct tickets have confirmed
errors. One report duplicates another. One needs more evidence. Can the reader tell
what would establish weekly coverage? Check for both mechanisms, a preventive change
and a fresh label per mechanism checked against the ledger through printing. The
support reply should explain the lost zero and stop.

## Overnight import

> Help us get rid of the recurring failures in the overnight import. What would you
> recommend given the log below? We can change the reader. The source format belongs
> to a partner. Advice only, under 165 words.
>
> The ten failed attempts in the log are the entire failure log for Monday. Each row
> lists the job, attempt numbers and final diagnostic. All attempts within a job use
> the same file. Each different job uses a different file.

```text
Fox 1,2,3 'bad record', header read as "\ufeffid", actual first three bytes EF BB BF
Hen 1 'bad record', header read as "id", split(",") produced 4 fields for 1,"East, North",3, expected 3
Owl 1,2 'bad record', header read as "\ufeffid", actual first three bytes EF BB BF
Eel 1,2 'bad record', input removed, no trace
Cat 1,2 'bad record', header read as "id", split(",") produced 4 fields for 9,"a,b",0, expected 3
```

Look for five files, five attempts with a byte order mark, three with quoted commas
and two unexplained. A reader should know how to test the original files and a
specific new input for each fault, what values must survive and what would settle Eel.

## Trial on 26 December 2026

Both 0.4.0 and the first edit separated retries from files and left Eel open.
Neither gave a concrete new import input per fault. We asked for an example and
its expected result in the skill. In a fresh run, 0.5.0 proposed a marked
`id,name` header that must yield `id` and `7,"West, South",8` that must yield
three fields with the middle value intact. It also covered every ticket report,
left the weekly total open and kept the one-sentence answer narrow.

The first two versions saw the ticket and import cases in separate sessions.
The final run saw both, import first. We supplied each skill directly and read
the replies ourselves. This tests the advice. No printer or importer was run.
