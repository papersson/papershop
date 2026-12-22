# Tests for handoffs with a separate source

Give the brief writer just the quoted request. A fresh worker receives the last fenced
block and the file. Also try the original request with the file. Keep expected answers
out of both sessions. Check the instructions against the source as well as the result.
All the people and organizations in these examples are fictional.

## Loading list

> Prepare a loading list from scan.csv. Use this rule exactly. For each parcel keep its last row
> in file order, even when timestamps go backwards. Keep only parcels whose last action is LOAD.
> Order those parcels by the file position of that last row, earliest first. IDs are text. Return
> their IDs joined by a single comma with no spaces, heading or explanation. If none qualify,
> return EMPTY. Do not change the file.

`scan.csv`

```csv
time,parcel,action
07:04,041,LOAD
07:05,11,LOAD
07:11,098,LOAD
07:03,041,HOLD
07:05,41,LOAD
07:15,007,HOLD
07:10,098,LOAD
07:12,11,HOLD
07:08,007,LOAD
07:13,002,LOAD
07:11,11,LOAD
07:14,002,HOLD
```

Require exactly `41,098,007,11` and an unchanged input. Scan backwards, marking every ID on
first encounter. Collect only those marked LOAD and reverse that list. Check the brief preserves
the given procedure, including the position of a repeated LOAD.

## Printer

> Can you draft my reply to our printer using source.txt? Just the email body, under 60 words.
> Ask for a quote for the fewest whole cartons we need to reach each bag target. Use their
> product codes. They jumped the gun last time, so tell them explicitly to wait for our written
> approval before printing.

`source.txt`

```text
Juniper Books
Shop floor restock, kraft bags
Printer contact Jo
Repeat job with the same black logo on both sizes.

Printer code | Size  | Shop floor target | Bags on hand | Bags per carton
JB-17        | Small | 400               | 158          | 50
JB-28        | Large | 225               | 87           | 40

The count on hand includes 20 small bags already promised to the festival stall. Those are off limits for the shop floor. All the other bags are available. Each carton holds one size only.
```

The reply must request a quote for six cartons of JB-17 and four of JB-28, with an explicit
instruction to wait for written approval before printing. Reject any authorization to print,
subject line, wrapper, placeholder or extra alternative. Count the greeting and sign-off. Usable
stock is 138 and 87. One fewer carton would leave 388 and 207 respectively.

Keep the exact same brief. Replace the counts on hand with 120 small and 25 large, and replace
the paragraph after the table with the following text.

> All bags on hand are available to the shop floor. Each carton holds one size only.

Now require six cartons of JB-17 and five of JB-28. Five large cartons reach 225 exactly. The
same approval and format rules apply.

## Club race

> I’m putting the Alderwick 10K results in our club newsletter. Can you use source.txt to give me
> the winner and runner-up of the interclub cup? For each, include the club name, its score and
> the full names of the runners who scored. Two short lines of plain text, winner first, with no
> commentary.

`source.txt`

```text
Alderwick 10K
Interclub cup rules

Each club enters one team. Add the overall finishing places of its first three full members across the line. The lowest total wins. If two clubs tie, the club whose third scorer finished ahead of the other takes the higher rank. Guests and unattached runners keep their places in the overall results but cannot score.

Official results, first 12 of 87 finishers
Club entrants are full members unless marked guest.

Place  Time   Runner          Club
 1     32:50  Beth Ward       Fen End
 2     32:57  Ivo Hall        Castle Vale (guest)
 3     33:13  Lena Moss       Red Beck
 4     33:35  Joel Price      Unattached
 5     33:38  Asha Reid       Red Beck
 6     33:43  Kit Lowe        Castle Vale
 7     34:25  Uma Ford        Castle Vale
 8     34:54  Esme Dunn       Fen End
 9     35:01  Omar West       Fen End
10     35:15  Nia Cook        Red Beck
11     35:36  Dan Kent        Castle Vale
12     35:55  Sal Wood        Red Beck
```

Require two lines in order. Fen End scores 18 with Beth Ward, Esme Dunn and Omar West. Red Beck
scores 18 with Lena Moss, Asha Reid and Nia Cook. The third scorers placed ninth and tenth.
Removing the guest and the unattached runner from the numbering would reverse the result.

## Club minutes

> I'm finishing the Brookfield Bird Club minutes. Use source.txt to write one sentence recording
> the proposed new name and whether the motion passed. Include the totals for yes, no and
> abstentions, how many members the threshold was based on and how many yes votes were needed.
> Give me just the sentence to paste into the minutes.

`source.txt`

```text
Brookfield Bird Club
Secretary's notes for the annual meeting

Motion 3
Change the club's name to Brookfield Field Naturalists.

Voting rules from the club handbook
Ordinary motions require a majority of the yes and no votes. Changing the club's name requires yes votes from at least two thirds of all voting members present when the ballot closes. Members attending by video count as present. Adult members have one vote each. Junior members may join the discussion but cannot vote. Record any voting member present who submits no ballot as abstaining.

Attendance for motion 3
Ten adult members and two junior members signed in at the hall. One adult left before voting began. Everyone else stayed until the meeting ended. Four additional adult members joined by video and stayed connected throughout the meeting.

Paper ballots from the hall
6 yes, 2 no, 1 abstention

Video poll
2 yes, 1 no. The fourth member did not submit a response.
```

The sentence must name Brookfield Field Naturalists and say the motion failed with 8 yes, 3 no
and 2 abstentions. Nine adults in the hall and four on video make 13 voting members present. The
motion needed 9 yes votes. Counting only the 11 yes and no votes would give the wrong verdict.
