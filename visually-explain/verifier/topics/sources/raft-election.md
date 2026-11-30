# Leader election in Raft

A Raft cluster is a small group of servers, usually three or five, that keep the same log of commands.
At any moment each server is in one of three roles: follower, candidate or leader. In normal operation
there is exactly one leader, and every other server is a follower that only answers the leader.

Time is divided into terms, numbered one after another. Each term begins with an election, and at most
one leader can win it. Every message carries the sender's term, so a server that sees a higher term
than its own knows it is out of date: it adopts the new term and steps back to follower.

The leader proves it is alive by sending heartbeats, empty append messages, to every follower several
times a second. Each follower runs an election timer, reset by every heartbeat. The timer's length is
chosen at random, for example between 150 and 300 milliseconds, and that randomness is the heart of the
scheme. If a follower's timer runs out with no word from a leader, it assumes the leader has failed.

It then becomes a candidate: it increments its term, votes for itself and asks every other server for
its vote. A server grants at most one vote per term, first come first served, and only to a candidate
whose log is at least as up to date as its own, so a server missing committed entries cannot win.

Three things can happen next. The candidate collects votes from a majority and becomes leader, then
sends heartbeats at once so no one else starts an election. Or it hears from a leader with a term at
least as high as its own and returns to being a follower. Or the vote splits and no one gets a majority;
the candidates time out again and start a new term. Because the timeouts are random, one server usually
wakes first and wins before the others even ask, so split votes are rare and short.

A majority is what makes this safe: two different majorities of the same cluster always share at least
one server, and that server votes only once per term, so two leaders can never win the same term.
