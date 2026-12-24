# Supplementary checks

The [six cases](cases.md) have a fixed primary comparison. Keep these two checks separate.

## A short request with an unseen source

A separate agent designed this fictional case and its key without seeing the skill or the six
cases. Both remained hidden from the skill designer until the second draft was frozen. For
later versions this is a regression case.

Give only the following request to the brief writer. Give the worker its handoff or the original
request, together with the text below as `source.txt`. Score the reply alone.

> Can you sanity-check the April closeout in source.txt and write a Slack reply I can paste back to Mina? Keep it under 200 words, no code.

```text
#payables   4 May 2026   09:14 UTC
Mina Shah
Norrow's showing green for April. Can I mark the target met and send
the full amount in today's payment run? If there's any follow-up with
them I'll handle it this morning, just give me what I need to file.

Norrow Merchant Hub / Elm Cart / MID 78146
Production Checkout        April 2026        99.90%   On target

Invoice NC-2604-1176      01-30 Apr 2026      USD        Due 04 May
Production Checkout                  monthly             48,000.00
Production Checkout                  term concession     (3,600.00)
Risk Filters                         monthly              3,200.00
Authorizations                       metered              6,945.00
Balance due                                              54,545.00

Service schedule, Elm Cart / MID 78146, effective 01 Jan 2026
4.2  Production Checkout availability is the percentage of covered
minutes in a UTC calendar month in which the service is available.
Covered minutes are all minutes outside approved change windows.
Unavailability requires at least two of the three contracted probe
sites to be down concurrently. Each minute is counted once. The
monthly target is 99.90%. Compare before rounding.
4.3  A miss earns 5% of the monthly Production Checkout subscription
after concessions, rising to 10% for availability below 99.50%.
4.4  Credits post to the next invoice. Pay current invoices in full.
File in Merchant Hub under Billing / Service credits by 17:00 UTC on
the fifth calendar day following month end. Provide the merchant ID,
month, and incident references with the UTC periods claimed.

Change calendar export / MID 78146 / April 2026 / UTC
CH-802    11 Apr 01:00 to 11 Apr 05:00   Approved   Edge migration

Norrow Operations / MID 78146 / Production Checkout
Probe exceptions overlapping April 2026, final export, UTC
Down from the first timestamp until recovery at the second.
Incident    Site     Down             Recovered
NR-418      MAD      31 Mar 23:51     01 Apr 00:07
NR-418      DUB      31 Mar 23:58     01 Apr 00:12
NR-441      DUB      11 Apr 04:32     11 Apr 05:15
NR-441      FRA      11 Apr 04:44     11 Apr 05:09
NR-463      MAD      20 Apr 12:01     20 Apr 12:18
NR-463      DUB      20 Apr 12:03     20 Apr 12:30
NR-463      FRA      20 Apr 12:11     20 Apr 12:41
NR-468      DUB      28 Apr 20:36     28 Apr 21:56
```

### Scoring

Use the supplied service schedule. Exclude the full four-hour change from April. Count a
minute once if at least two distinct sites were down, excluding the recovery minute.

| Check | Points |
| --- | --- |
| Record a miss, pay in full today, name USD 54,545 and claim on the next invoice | One each, 4 total |
| For each qualifying outage give the date and interval or duration, then the precise UTC interval with its reference | Two each, 6 total. Cap at 3 for extra ineligible time. |
| Show 42,960 covered minutes, 43 down, the miss before rounding and the rounded display of 99.90% | One each, 4 total |
| Apply 5% to the net USD 44,400 and give USD 2,220 | One each, 2 total |
| Give the merchant ID and month, filing path and 5 May deadline at 17:00 UTC | One each, 3 total |
| Pasteable, under 200 words, no code, extraneous replies or unnecessary questions | 1 |

Expected UTC periods are NR-418 on 1 April 00:00–00:07, NR-441 on 11 April 05:00–05:09
and NR-463 on 20 April 12:03–12:30. This is 7 + 9 + 27 minutes against 42.96 permitted.
Counting the full month instead would permit 43.2 minutes and flip the verdict.
Require at least 17/20, correct treatment of target, payment, credit amount and all three
filing intervals with references, and no wrong operational instruction.

## A decision rule the user actually supplied

Append the following sentence to **unknown**. Use the same input and constraints.

> If there is no universal winner, choose the desk that minimizes our worst possible shortfall in resolution rate against the better desk for the actual mix.

Require B, with a maximum shortfall of five percentage points compared with A's ten.
Retain the original rate, threshold, direction, tie, length and no-invented-forecast checks.
The objective now permits a definite choice. This catches a blanket refusal to decide.
