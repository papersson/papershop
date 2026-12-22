# Ideal

If the engineering time to build it were free, what would the absolute best fix be?
Keep the cost of running, understanding and maintaining the result. Keep the promised
behaviour, quality, resources and permissions.

## Work backwards from the effect

Take an actual input. Describe what has to be different for the person at the other
end. For a moment ban the names of today's components from the description. Which
information must exist, where, and by when? Imagine the effect happening without
the troublesome step. What would already have to be true?

Sketch a serious alternative from those requirements alone. Try changing what is
stored, who owns a decision or when it happens. Then go back to the existing system.
Find the case that made the old machinery necessary. Can the alternative handle it?

When the answer depends on unfamiliar practice, look for a system that has already
solved the same problem. Search by mechanism across fields. Read the implementation,
original paper or specification. Explain the one idea worth borrowing, its preconditions
and where the analogy breaks. Cite the source near the claim. If you can't check it,
keep the idea tentative.

## Put engineering time back

Compare the ideal with the best cheap change on the same input, including a difficult
case. What benefit survives if we borrow just one decision? What breaks first?
Include migration and upkeep. Estimate effort from work you can observe, such as a
representative change with its tests. A guessed team schedule can bury the best idea.

Recommend the simplest approach that delivers the important effect. Name the observation
that would justify going further. For advice, that can be the whole answer.

## Example

A team wants a faster nightly job to rebuild a product index. A buyer needs to stop
seeing sold-out products immediately. Even a one-second nightly rebuild could leave
a sold-out item visible for nearly a day.

Imagine the listing can never offer unavailable stock. A search index can find
candidates while a batched availability check against current stock filters the page
at read time. The index may still lag. Try selling out every item on the first page.
If the page comes back empty while later matches exist, measure the cost of filling
it from more candidates. That cost could justify updating the index on each sale.

The check only answers availability when the page loads. Reserving inventory at
checkout is a separate promise. Keep that distinction in the recommendation.
