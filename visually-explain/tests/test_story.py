"""The story's parser: real films from the contract spike, converted by hand, and one test per refusal."""
import pytest

from film import story
from film.direction import Hold, InstanceName, Light, Mark, MemberId, Move, PartName, Pose, PoseName, Target, Type
from film.story import Refusal, parse_chapter, parse_plan

# spikes/contract/samples/1min-hash-sonnet-1.txt, the judges' first pick, in the new format
HASH_PLAN = """\
T How a hash table handles collisions
R Two keys that hash to one slot share it as a chain, and a lookup walks the chain.
X a five-slot table; toy hash = first letter's place in the alphabet mod 5; "bee" (b=2, slot 2), "guy" (g=7, 7 mod 5 = 2, slot 2)
L warm, mechanical
C tag | a key we want to file | name, string | rest, slide | small
C hasher | the hash function | gear, number_window | idle, compute | medium
C table | the hash table with five slots numbered 0 to 4 | slot0, slot1, slot2, slot3, slot4 | empty, clash, filled | wide
C chain | the linked entries kept in one slot | bee_link, guy_link | single, linked, scan | medium
H 1 Two keys that land in one slot share it as a chain. | hash function, collision, chain, chaining | opens: one tag alone | closes: both entries glowing in slot two
"""

HASH = """\
B One key on a nearly empty screen.
S This tag says bee, and we want to file it somewhere.
> tag.slide @file
B A hash function picks a slot.
S A *hash function* turns a key into a slot number.
> hasher.idle @hash
S Same key, same number, every time.
> hold
S Our table has five slots, numbered zero to four.
> table.empty @five
S Ours takes the first letter's place in the alphabet, and keeps the remainder after dividing by five.
> hasher.compute @remainder
S B is second, so bee lands in slot two.
> tag -> table.slot2 @two
B A second key lands in the same slot.
S Now guy arrives.
> tag:guy.rest @guy
S G is seventh, and seven leaves remainder two.
> hasher.compute (2) @two
S That's a *collision*: two keys, one slot.
> table.clash @collision
B The slot holds a chain.
S We don't overwrite. Each slot holds a *chain*, a short line of linked entries.
> chain.single @chain
> chain -> table.slot2
S Each entry keeps its key, so we can tell them apart.
> table.filled
S Guy just links on behind bee. We call this *chaining*.
> chain.linked @links
> tag:guy -> chain.guy_link @Guy
B Lookup walks the chain.
S To find guy later, we hash it, jump to slot two, and walk the chain.
> chain.scan @walk
S Bee first, no. Guy, yes.
> tag:guy.rest @Guy
S Searching a short chain is still quick.
> hold
S Slots stay shared, but nothing gets lost.
> chain.linked
"""

# spikes/contract/samples/1min-tcp-opus-1.txt
TCP_PLAN = """\
T Why TCP needs a three-way handshake
R Each side announces its starting number and hears it confirmed; the middle message does two jobs, so it takes three.
X laptop starts at sequence number 1000, server at 5000; SYN 1000, then SYN 5000 with ACK 1001, then ACK 5001
L cool, paper
C laptop | the client starting the connection | screen, counter | idle, counting, waiting, connected | medium
C server | the machine being contacted | rack_lights, counter | asleep, learned, counting, unsure, connected | medium
C packet | one TCP message on the wire | envelope, flag_stamp | syn, syn_ack, lost, ack | small
H 1 The third message tells the server its own number arrived. | sequence number, SYN, ACK | opens: a laptop alone | closes: both counters linked by a line
"""

TCP = """\
B A laptop wants to talk to a server, but each side numbers its bytes from its own start.
S A laptop wants to talk to a server.
> laptop.idle @laptop
S Every byte it sends gets a number, called a *sequence number*, so the server can spot gaps and put things in order.
> laptop.counting (1000) @sequence
S But the server can't guess where we start counting.
> server.asleep @server
B The laptop announces its starting number with a SYN.
S So the laptop sends a packet called a *SYN*, short for synchronize: we start at one thousand.
> packet.syn (SYN 1000) @SYN
S The server now knows our number.
> server.learned (1000) @knows
B The server confirms it and announces its own number.
S It replies with an *ACK*, an acknowledgement: the next byte I expect is one thousand and one.
> packet.syn_ack (ACK 1001) @ACK
S In the same packet, it sends its own SYN: I start at five thousand.
> server.counting (5000) @five
B The server can't yet tell whether its own number arrived.
S Now the laptop knows both numbers.
> laptop.waiting (1000, 5000) @both
S But the server still doesn't know its number arrived.
> server.unsure @doesn't
S Maybe that reply got lost on the way.
> packet.lost @lost
B The third message closes the loop.
S So the laptop sends one last ACK: expecting five thousand and one.
> packet.ack (ACK 5001) @ACK
S Each side has now announced its number and heard it confirmed, and the middle trip did two jobs at once.
> laptop.connected @confirmed
> server.connected @confirmed
"""

CODE_PLAN = HASH_PLAN.replace("H 1", "K find python\n def find(table, key):\n\n     return table[hash(key) % 5]\nH 1")


def swap(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def refused(text, plan, match, n=1):
    with pytest.raises(Refusal, match=match) as e:
        parse_chapter(text, plan, n)
    return e.value


# --- what parses ---------------------------------------------------------------------------------

def test_the_hash_film_parses_with_its_words_and_changes():
    plan = parse_plan(HASH_PLAN, 1)
    ch = parse_chapter(HASH, plan, 1)
    assert plan.cast["table"].size == "wide" and plan.heads[0].opens == "one tag alone"
    assert len(ch.beats) == 5 and len(ch.sentences) == 16
    s = ch.sentences[1]
    assert s.text == "A hash function turns a key into a slot number." and s.introduces == ("hash function",)
    assert s.changes == (Pose(InstanceName(MemberId("hasher")), PoseName("idle"), cue=1),)
    two = ch.sentences[5]
    assert two.changes[0] == Move(InstanceName(MemberId("tag")), Target(InstanceName(MemberId("table")), PartName("slot2")), cue=8) and two.words[8] == "two"
    assert ch.sentences[7].changes[0] == Pose(InstanceName(MemberId("hasher")), PoseName("compute"), "2", cue=7)
    assert ch.sentences[9].beat == 3 and ch.sentences[9].changes[1].cue is None


def test_the_tcp_film_parses():
    ch = parse_chapter(TCP, parse_plan(TCP_PLAN, 1), 1)
    assert [s.introduces for s in ch.sentences if s.introduces] == [("sequence number",), ("SYN",), ("ACK",)]
    assert ch.sentences[7].changes[0] == Pose(InstanceName(MemberId("laptop")), PoseName("waiting"), "1000, 5000", cue=4)
    assert ch.sentences[8].changes[0].cue is not None
    assert ch.sentences[8].words[ch.sentences[8].changes[0].cue] == "doesn't"


def test_a_plan_writes_back_as_itself():
    for text in (HASH_PLAN, TCP_PLAN, CODE_PLAN):
        plan = parse_plan(text, 1)
        assert parse_plan(story.plan_text(plan), 1) == plan
    assert parse_plan(CODE_PLAN, 1).code["find"].lines == ("def find(table, key):", "", "    return table[hash(key) % 5]")


def test_words_are_split_at_spaces_with_punctuation_stripped():
    assert story.split_words('We hash("cat") — "twenty-two", isn\'t it?') == ("We", 'hash("cat', "twenty-two", "isn't", "it")


def test_at_word_ignores_case_and_punctuation_and_counts_occurrences():
    plan = parse_plan(HASH_PLAN, 1)
    ch = parse_chapter(swap(HASH, "> hasher.compute (2) @two", "> hasher.compute (2) @TWO"), plan, 1)
    assert ch.sentences[7].changes[0].cue == 7
    s = swap(HASH, "S Now guy arrives.\n> tag:guy.rest @guy", "S Now guy arrives, and guy waits.\n> tag:guy.rest @guy#2")
    assert parse_chapter(s, plan, 1).sentences[6].changes[0].cue == 4
    # #2 of a word said once lands on it; of a word said twice, #3 is refused
    assert parse_chapter(swap(HASH, "@guy\n", "@guy#2\n"), plan, 1).sentences[6].changes[0].cue == 1
    refused(swap(s, "@guy#2", "@guy#3"), plan, "the sentence has 2 words 'guy'")


def test_a_refused_change_does_not_make_its_sentence_a_hold():
    # the sentence before is a hold; its follower's one change is refused, and only that is reported
    r = refused(swap(HASH, "> tag:guy.rest @guy", "> tag:guy.rest @nobody"), parse_plan(HASH_PLAN, 1), "nobody")
    assert "hold" not in r.reason


def test_code_types_and_marks():
    plan = parse_plan(CODE_PLAN, 1)
    ch = parse_chapter(swap(HASH, "> hold\nS Our", "> find.type 1-3 @number\nS Our").replace(
        "> table.filled", "> find.mark 2"), plan, 1)
    assert ch.sentences[2].changes[0] == Type(InstanceName(MemberId("find")), 1, 3, "1-3", cue=3)
    assert ch.sentences[10].changes[0] == Mark(InstanceName(MemberId("find")), 2, "2")
    ch01 = parse_chapter(swap(HASH, "> table.filled", "> find.mark 01"), plan, 1)
    assert ch01.sentences[10].changes[0] == Mark(InstanceName(MemberId("find")), 1, "01")


# --- what the parser refuses: one test each ------------------------------------------------------

def test_refuses_an_undeclared_member():
    refused(swap(HASH, "> table.filled", "> drawer.open"), parse_plan(HASH_PLAN, 1), "'drawer' is not in the plan")


def test_refuses_a_name_that_is_neither_pose_nor_part():
    e = refused(swap(HASH, "> table.filled", "> table.glowing"), parse_plan(HASH_PLAN, 1),
                "table has no pose or part 'glowing'; its poses are empty, clash, filled, its parts slot0, slot1")
    assert e.line == HASH.splitlines().index("> table.filled") + 1


def test_a_part_after_the_dot_points_at_it():
    ch = parse_chapter(swap(HASH, "> table.filled", "> table.slot2 (bee, guy) @key"), parse_plan(HASH_PLAN, 1), 1)
    s = next(s for s in ch.sentences if s.text.startswith("Each entry keeps"))
    assert s.changes[0] == Light(InstanceName(MemberId("table")), PartName("slot2"), "bee, guy", cue=4)  # Each entry keeps its *key*


def test_refuses_an_undeclared_part():
    refused(swap(HASH, "> tag -> table.slot2", "> tag -> table.slot9"), parse_plan(HASH_PLAN, 1), "no part 'slot9'")


def test_refuses_an_undeclared_code_block():
    refused(swap(HASH, "> table.filled", "> table.type 1-2"), parse_plan(HASH_PLAN, 1), "not a code block")
    refused(swap(HASH, "> table.filled", "> find.mark 4"), parse_plan(CODE_PLAN, 1), "within 1-3")


def test_refuses_an_at_word_the_sentence_lacks():
    refused(swap(HASH, "> table.clash @collision", "> table.clash @clash"), parse_plan(HASH_PLAN, 1), "no word")


def test_refuses_a_third_change():
    refused(swap(HASH, "> table.filled", "> table.filled\n> chain.linked\n> tag.rest"), parse_plan(HASH_PLAN, 1),
            "third change")


def test_refuses_a_sentence_over_24_words():
    long = "S " + " ".join(["word"] * 25) + "\n> hold\n"
    refused(swap(HASH, "B Lookup", long + "B Lookup"), parse_plan(HASH_PLAN, 1), "25 words")


def test_refuses_a_value_over_14_characters():
    refused(swap(HASH, "(2) @two", "(two, the remainder) @two"), parse_plan(HASH_PLAN, 1), "at most 14")


def test_refuses_a_term_used_before_its_mark():
    e = refused(swap(HASH, "S Same key, same number", "S Same key, same chain"), parse_plan(HASH_PLAN, 1),
                "used before it is introduced")
    assert "*chain*" in e.reason


def test_refuses_a_term_of_a_later_chapter():
    plan = parse_plan(swap(HASH_PLAN, "hash function, collision, chain, chaining | opens: one tag alone | closes: both entries glowing in slot two",
                           "hash function, collision | opens: one tag | closes: a clash\nH 2 Chains | chain, chaining | opens: a clash | closes: a chain"), 2)
    refused(HASH, plan, "belongs to chapter 2")


def test_refuses_a_term_the_chapter_does_not_own():
    refused(swap(HASH, "Same key, same number", "Same *key*, same number"), parse_plan(HASH_PLAN, 1),
            r"\*key\* is not a term of the plan")


def test_refuses_a_term_never_introduced():
    refused(swap(HASH, "We call this *chaining*", "We call this linking"), parse_plan(HASH_PLAN, 1), "no sentence marks")


def test_refuses_a_member_no_chapter_uses():
    plan = parse_plan(swap(HASH_PLAN, "C chain", "C lamp | a light | bulb | on | small\nC chain"), 1)
    refused(HASH, plan, "no chapter uses lamp")
    ch = parse_chapter(HASH, parse_plan(HASH_PLAN, 1), 1)
    with pytest.raises(Refusal, match="lamp"):
        story.check_cast(parse_plan(swap(HASH_PLAN, "C chain", "C lamp | a light | bulb | on | small\nC chain"), 1),
                         [story.named(ch)])


def test_refuses_a_sentence_without_a_change():
    refused(swap(HASH, "S Now guy arrives.\n> tag:guy.rest @guy\n", "S Now guy arrives.\n"),
            parse_plan(HASH_PLAN, 1), "needs a '>' line")


def test_refuses_a_chapter_far_from_a_minute():
    short = "\n".join(HASH.splitlines()[:25]) + "\n"
    refused(swap(short, "We don't overwrite. Each slot holds a *chain*", "We keep a *chain* and call it *chaining*"),
            parse_plan(HASH_PLAN, 1), "spoken words; a chapter is a minute")


def test_refuses_a_term_introduced_on_a_still_picture():
    refused(swap(HASH, "> table.clash @collision", "> hold"), parse_plan(HASH_PLAN, 1), "introduces 'collision' shows nothing")


def test_every_refused_line_is_named_at_once():
    bad = swap(swap(HASH, "> table.filled", "> table.glowing"), "> table.clash @collision", "> table.clash @clash")
    e = refused(bad, parse_plan(HASH_PLAN, 1), "line 21: @clash")
    assert "line 27: table has no pose or part 'glowing'" in str(e)


def test_refuses_hold_beside_a_change():
    refused(swap(HASH, "> table.filled", "> table.filled\n> hold"), parse_plan(HASH_PLAN, 1), "stands alone")


@pytest.mark.parametrize("old, new, match", [
    ("H 1 Two", "H 2 Two", "out of order"),
    ("| wide", "| huge", "size 'huge'"),
    ("X a five-slot table; toy hash = first letter's place in the alphabet mod 5; \"bee\" (b=2, slot 2), \"guy\" (g=7, 7 mod 5 = 2, slot 2)",
     "X two keys and a table", "no values"),
    ("| idle, compute |", "| idle, gear |", "both a part and a pose"),
    ("L warm, mechanical\n", "", "no L line"),
    ("collision, chain, chaining", "collision, chain, chaining, Collision", "already belongs"),
    ("T How", "Title How", "every line is a tag"),
    ("collision, chain, chaining", "collision, chain, chaining, hash", "'hash' is inside term 'hash function'"),
    ("| rest, slide | small", "| rest, exit | small", "not \\["),
])
def test_refuses_a_malformed_plan(old, new, match):
    with pytest.raises(Refusal, match=match):
        parse_plan(swap(HASH_PLAN, old, new), 1)


def test_refuses_a_plan_with_the_wrong_number_of_chapters():
    with pytest.raises(Refusal, match="1 H lines; this film has 5"):
        parse_plan(HASH_PLAN, 5)


def test_refuses_two_holds_in_a_row():
    refused(swap(HASH, "nothing gets lost.\n> chain.linked", "nothing gets lost.\n> hold"), parse_plan(HASH_PLAN, 1),
            "second hold in a row")


def test_a_pose_the_member_already_shows_while_lit_is_dropped():
    plan = parse_plan(HASH_PLAN, 1)
    said = lambda ch: next(s for s in ch.sentences if s.text.startswith("Each entry"))
    # alone in its sentence it leaves a hold, and the limit on holds still counts it
    assert said(parse_chapter(swap(HASH, "> table.filled", "> chain.single"), plan, 1)).changes == (Hold(),)
    refused(swap(HASH, "> tag:guy.rest @Guy\nS Searching", "> chain.scan\nS Searching"), plan, "second hold in a row")
    # beside a change that moves something, it is dropped and the sentence keeps its other change
    ch = parse_chapter(swap(HASH, "> table.filled", "> chain.single\n> table.filled"), plan, 1)
    assert said(ch).changes == (Pose(InstanceName(MemberId("table")), PoseName("filled")),)
    # the same pose after another member was lit moves the light, so it stands (tag:guy.rest @Guy in HASH)
    parse_chapter(HASH, parse_plan(HASH_PLAN, 1), 1)


def test_a_term_on_a_pose_already_shown_is_refused():
    text = swap(swap(HASH, "> table.filled", "> chain.linked"), "> chain.linked @links\n> tag:guy -> chain.guy_link @Guy",
                "> chain.linked")
    refused(text, parse_plan(HASH_PLAN, 1), "introduces 'chaining' changes nothing")


def test_a_shortened_id_is_read_as_the_one_member_it_begins_or_ends():
    plan = parse_plan(HASH_PLAN.replace("C tag ", "C key_tag ").replace("C hasher ", "C hash_function "), 1)
    ch = parse_chapter(HASH.replace("tag", "key_tag").replace("> key_tag.slide", "> tag.slide")
                       .replace("hasher", "hash"), plan, 1)
    assert story._who(ch.sentences[0].changes[0]) == (InstanceName(MemberId("key_tag")),)
    assert {
        InstanceName(MemberId("key_tag")),
        InstanceName(MemberId("key_tag"), "guy"),
        InstanceName(MemberId("hash_function")),
    } <= {w for s in ch.sentences for c in s.changes for w in story._who(c)}
    # an id two members could be is refused
    two = parse_plan(HASH_PLAN.replace("C tag ", "C key_tag ").replace("C hasher ", "C key_hasher "), 1)
    refused(HASH.replace("tag", "key_tag").replace("> key_tag.slide", "> key.slide"), two, "'key' is not in the plan")


def test_refuses_a_beat_too_long_to_rest_after():
    first, *rest = HASH.splitlines()
    one_beat = "\n".join([first] + [line for line in rest if not line.startswith("B ")])
    refused(one_beat, parse_plan(HASH_PLAN, 1), "split it with a new B line")


@pytest.mark.parametrize("beats", [2, 6])
def test_refuses_a_chapter_without_three_to_five_beats(beats):
    lines = HASH.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("B ")]  # five
    if beats == 2:
        kept = [line for i, line in enumerate(lines) if not line.startswith("B ") or i in starts[:2]]
    else:
        kept = lines[:starts[1] + 3] + ["B Same key, same number."] + lines[starts[1] + 3:]
    e = refused("\n".join(kept) + "\n", parse_plan(HASH_PLAN, 1), f"{beats} beats; a chapter has 3 to 5")
    assert e.line == 1


@pytest.mark.parametrize("sentence, term", [("A laptop sends SYN-ACK to a server.", "'syn'"),
                                            ("A laptop starts its sequence-number count.", "'sequence number'")])
def test_a_hyphen_does_not_hide_a_term(sentence, term):
    refused(swap(TCP, "S A laptop wants to talk to a server.", f"S {sentence}"), parse_plan(TCP_PLAN, 1),
            f"{term} is used before it is introduced")


def test_refuses_a_hyphenated_term_before_its_mark():
    refused(swap(HASH, "S Now guy arrives.", "S Now guy arrives, collision-bound."), parse_plan(HASH_PLAN, 1),
            "'collision' is used before it is introduced")


@pytest.mark.parametrize("at", ["@file#0", "@absent#0"])
def test_refuses_occurrence_zero(at):
    refused(swap(HASH, "> tag.slide @file", f"> tag.slide {at}"), parse_plan(HASH_PLAN, 1), "name one of its words")


@pytest.mark.parametrize("plan, change", [
    (HASH_PLAN, "> table.exit 999"),
    (HASH_PLAN, "> table.exit (this value is much longer than fourteen characters)"),
    (CODE_PLAN, "> find.type 1-3 (this value is much longer than fourteen characters)"),
    (CODE_PLAN, "> find.mark 2 (two)"),
])
def test_refuses_arguments_a_verb_does_not_take(plan, change):
    refused(swap(HASH, "> table.filled", change), parse_plan(plan, 1), "takes")



# --- the narration names what was asked ----------------------------------------------------------

TCP_ASKED = "Why does TCP need a three-way handshake?"
UNNAMED = swap(TCP, "S Maybe that reply got lost on the way.", "S Maybe that reply got lost.")  # as the real film:
OPENING = "S A laptop wants to talk to a server."  # the mechanism well told, and never TCP or handshake


def opening(text, said):
    return swap(text, OPENING, f"S {said}")


@pytest.mark.parametrize("request_, words", [
    (TCP_ASKED, ("handshake", "need", "tcp", "three", "way")),  # "why" and "does" only ask
    ("Explain to me how a JSON parser works, in a short video", ("json", "parser")),
    ("How do 3 Raft nodes elect a leader?", ("elect", "leader", "nodes", "raft")),
])
def test_a_request_is_about_its_words_less_function_words_and_asking_words(request_, words):
    assert story.request_words(request_) == words


def test_a_one_minute_film_that_never_names_the_request_is_refused_with_its_words():
    plan = parse_plan(TCP_PLAN, 1)
    parse_chapter(UNNAMED, plan, 1)  # without a request there is nothing to name
    with pytest.raises(Refusal, match=r"says 0 of the words .*\(handshake, need, tcp, three, way\); say at least 2") as e:
        parse_chapter(UNNAMED, plan, 1, TCP_ASKED)
    assert e.value.line == 1  # the repair turn is pointed at the opening, where the naming belongs


def test_two_request_words_are_enough_a_plural_and_a_possessive_counting():
    plan = parse_plan(TCP_PLAN, 1)
    named = opening(UNNAMED, "A laptop wants to talk to a server, and TCP's handshakes start it.")
    assert parse_chapter(named, plan, 1, TCP_ASKED).sentences[0].text.endswith("handshakes start it.")
    with pytest.raises(Refusal, match="says 1 of the words"):
        parse_chapter(opening(UNNAMED, "A laptop wants to talk to a server over TCP."), plan, 1, TCP_ASKED)


def test_a_spoken_form_counts_as_the_written_one():
    plan = parse_plan(TCP_PLAN, 1)
    parse_chapter(opening(UNNAMED, "A laptop wants to send a server some jason."), plan, 1, "How is JSON sent?")
    with pytest.raises(Refusal, match=r"says 0 of the words .*\(json, sent\); say at least 1"):  # two words: one is enough
        parse_chapter(UNNAMED, plan, 1, "How is JSON sent?")


def test_a_longer_film_is_checked_over_all_its_chapters_at_once():
    plan = parse_plan(TCP_PLAN, 1)
    first = parse_chapter(opening(UNNAMED, "A laptop wants to talk to a server over TCP."), plan, 1)
    story.check_request(TCP_ASKED, [first, parse_chapter(TCP, plan, 1)])  # tcp, then "way" in "on the way"
    with pytest.raises(Refusal, match="says 1 of the words"):
        story.check_request(TCP_ASKED, [first, parse_chapter(UNNAMED, plan, 1)])


@pytest.mark.parametrize("said, refused", [
    ("The order number is 5561234567.", True),
    ("It reads 556123-4567 on the form.", True),
    ("Call 08 123 45 67 for help.", True),
    ("It costs 1250 kronor in 2026.", False),
    ("Slot 2 holds 14 keys.", False),
])
def test_a_long_number_is_never_read_aloud(said, refused):
    from film.story import parse_chapter
    plan = parse_plan(HASH_PLAN, 1)
    text = f"B a\nS One key arrives.\n> hold\nS {said}\n> hold\n"  # a sentence first: refusals are then gathered
    try:
        parse_chapter(text, plan, 1)
    except story.Refusal as r:
        assert ("long number" in str(r)) == refused
    else:
        assert not refused


# --- what the voice cannot say (story.UNSAID, measured from the voice's phonemes) -----------------------

SAME = "S Same key, same number, every time."


@pytest.mark.parametrize("said, form, write", [
    ("It cools all the way down to -10 °C.", '"°C"', '"degrees Celsius"'),  # a real five-minute film
    ("It is 37 ℃ inside.", '"°C"', '"degrees Celsius"'),
    ("It drops to -10 overnight.", '"-10"', '"minus ten"'),
    ("We compute x-1 here.", '"-10"', '"minus ten"'),
    ("Lines 1-3 are typed.", '"1-3"', '"one to three"'),
    ("We wait 5–10 minutes.", '"1-3"', '"one to three"'),
    ("It takes ~5 seconds.", '"~"', '"about"'),
    ("The key -> slot two.", '"->"', "the words"),
    ("The key → slot two.", '"→"', "the words"),
    ("It is 5 µm wide.", '"µ"', '"micrometres'),
    ("We square it, x^2 here.", '"^"', '"x squared"'),
    ("We take 1/2 of it.", '"1/2"', '"half"'),
    ("We check a != b first.", '"!="', '"is not equal to"'),
    ('We compute hash("cat") % 8 now.', '"% 8"', '"the remainder after dividing by eight"'),
    ("We take 3x the space.", '"3x"', '"three times"'),
    ("It goes to 192.168.1.10 next.", '"192.168.1.10"', '"192 dot 168'),
    ("It takes 10 ms to answer.", '"ms"', "the unit's name"),
    ("The ratio is 3:1 here.", '"3:1"', '"three to one"'),
])
def test_refuses_a_form_the_voice_drops_or_says_wrongly(said, form, write):
    r = refused(swap(HASH, SAME, f"S {said}"), parse_plan(HASH_PLAN, 1), "the voice cannot say")
    assert form in r.reason and write in r.reason


@pytest.mark.parametrize("said", [
    "It cools to minus ten degrees Celsius.", "The angle is 90° here.", "It drops to −10 overnight.",
    "The error is ±2 grams.", "It is 3 × 4 cells.", "We take 12 ÷ 4 here.", "The value is ≈ 3, ≤ 4 and ≥ 2.",
    "It is 50% full.", "It costs $4.99 today.", "Lookup is O(1) here.", "We set x = 3 first.",
    "We do 7 mod 5 here.", "It holds 1,000,000 keys in 3.12 seconds.", "COVID-19 and SHA-256 and UTF-8.",
    "A 3-way handshake.", "It runs at 3 GHz.",
])
def test_forms_the_voice_says_right_are_taken(said):
    parse_chapter(swap(HASH, SAME, f"S {said}"), parse_plan(HASH_PLAN, 1), 1)
