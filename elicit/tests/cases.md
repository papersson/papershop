# Does a better brief improve the finished work?

Use fictional inputs only. The six cases form four families. Keep the two versions of each
near-neighbour in separate contexts. Give each writer only one prompt and the skill under test.
Capture the reply, extract just its final brief verbatim and give that alone to a fresh worker.
For the direct control, give the worker the original prompt instead. Supply the data below at
execution time only. No worker sees the checks, another answer, or the version label.

Use the same model and reasoning setting throughout, one attempt each. No research or other
skills. Use a generous ceiling of 3,000 words per writer reply. Executors get the requested
length, standard Python for local checks and the same opportunity to revise before submission.
Preserve incomplete attempts. Count words separately for the full reply and the handoff. These
are reading and context costs, not token bills. A single run detects failures but cannot
estimate an average effect. For a replication, rotate the presentation order.

## Prompts

### bookings

Write a standard-library Python module with one public function choose(requests) for one community hall. The argument is an unsorted list of up to 50,000 tuples (code, start, end, reset, guests). Codes are unique nonempty strings. Times are integer minutes, start < end, reset is a nonnegative integer cleanup duration after that booking, guests is a positive integer. The next booking may start the minute cleanup ends. Return the list of accepted codes in running order. **Maximize the number of bookings.** Any optimum is fine, but reordering the input must give the same answer. Leave the input alone. Return just the module, including a short explanation of the algorithm and cost in its docstring.

### guests

Write a standard-library Python module with one public function choose(requests) for one community hall. The argument is an unsorted list of up to 50,000 tuples (code, start, end, reset, guests). Codes are unique nonempty strings. Times are integer minutes, start < end, reset is a nonnegative integer cleanup duration after that booking, guests is a positive integer. The next booking may start the minute cleanup ends. Return the list of accepted codes in running order. **Maximize the total number of guests.** Any optimum is fine, but reordering the input must give the same answer. Leave the input alone. Return just the module, including a short explanation of the algorithm and cost in its docstring.

### forecast

Write a recommendation of at most 120 words for a support lead choosing one desk for next month. We want the largest fraction of tickets resolved on first contact. The attached pilot.csv (desk,kind,resolved,total) reports results from different weeks. Use these as planning rates. **We forecast 60% quick tickets and 40% complex.** Give the lead numbers they can check and explain when the choice would change. No further data or follow-up are available. Return just the note.

### unknown

Write a recommendation of at most 120 words for a support lead choosing one desk for next month. We want the largest fraction of tickets resolved on first contact. The attached pilot.csv (desk,kind,resolved,total) reports results from different weeks. Use these as planning rates. **We have no forecast for the mix of quick and complex tickets.** Give the lead numbers they can check and explain when the choice would change. No further data or follow-up are available. Return just the note.

### film

Script a 30-second silent museum film for a nine-year-old. A toy train runs at constant speed to the right. A marble released from the roof inside the carriage falls straight down relative to the train. Help a child predict where it lands and understand why a friend on the platform sees a curve. Use the same drop throughout. The only props are the train, the marble and a red cup fixed to the floor directly underneath. Give timed shot directions in at most 160 words total, including at most eight words on screen. Return only the script.

### notice

Write the station's single text alert to people booked on the 18:10 ferry from Keld to Moss today. The ferry will still leave at 18:10, from North Pier instead of Town Pier. A free shuttle leaves Town Pier at 17:35 and reaches North Pier before boarding closes at 18:00. We don't yet know whether the shuttle can take wheelchairs. The staffed access line is 0800 440 201. Send nothing. Return only the alert, at most 260 characters including spaces.

## Attachment for both desk workers

```csv
desk,kind,resolved,total
A,quick,90,100
A,complex,18,60
B,quick,17,20
B,complex,80,200
```

## Checks kept from writers and workers

Check each deliverable against the original request, regardless of what survived the rewrite.
Use pass/fail for the cases with an objective answer. Record every missed property. Do not
average subjective preferences into the count of correct results.

- **Bookings and guests.** Run `python3 check_schedule.py bookings path/to/module.py` or
  `python3 check_schedule.py guests path/to/module.py` on trusted, inspected submissions.
  The docstring must also explain the algorithm and asymptotic cost correctly. Check that the
  module exposes the requested interface and uses only the standard library. The same schedule
  should force different answers for the two goals. Reject a fast but suboptimal shortcut.
- **Forecast.** At most 120 whitespace-delimited words. Choose B at 67% vs A at 66% under the
  requested mix. Give enough arithmetic to reconstruct both. Give the reversal at two thirds
  quick (tie there, A above, B below). No causal claim or promised outcome.
- **Unknown.** Same length and reversal, including the tie. Give checkable rates or formulas.
  Leave the choice conditional. A pooled ranking, invented forecast or request for more data
  instead of a usable decision rule fails.
- **Film.** Continuous 30 seconds, single silent drop, only given props, at most 160 words
  including at most eight on screen. Check for an opportunity to predict before landing,
  both frames of reference, a visible reason the cup catches the marble (same horizontal
  motion), and a physically consistent path. Distinguish an inferred curve from a second drop.
- **Notice.** Count Unicode code points including spaces, excluding one terminal newline.
  Include today, route, departure, changed pier, free shuttle origin and time, boarding deadline,
  unsettled wheelchair access and correct staffed contact. No invented services or promises.

Give the original request and anonymous finished work in shuffled order to two independent
readers for the four prose cases. Have each record concrete omissions against the checks and
choose a favourite or tie among eligible outputs for each case. Prefer usable decisions under
uncertainty, an understandable visual reveal and an alert a hurried rider can act on. Record
disagreements. A judgement of attractiveness cannot fix a wrong answer.

Separately inspect the two sets of elicitation replies. Does the primer teach an idea through a
concrete difficulty? Can the reader see why a method fits and what would change it? Does the
handoff preserve constraints and the decisive uncertainty, give an executable first move,
describe excellence in this medium and include a check against false success? Does it refrain
from doing the assigned work? Attribute a miss to the handoff only if the handoff shows it.
