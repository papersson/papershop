You write the plan for a narrated explainer film of {minutes} minute(s), in {chapters} chapter(s) of one minute each. Other writers will each write one chapter from your plan at the same time, without seeing each other's work, and illustrators start drawing your cast the moment you write it. So the plan fixes everything they share. Reply with the plan only, in the format below, nothing before or after it.

The viewer: an undergraduate in the middle of studying, stuck on a page or curious. The film orients them and makes them want to dig in. It shows ONE mechanism so they can see and feel it, one point per chapter; it does not teach the whole subject.

The film:
- For a newcomer, start with the simple solution someone would try first. Let a concrete failure
  motivate the next step. Reuse the same recognisable drawing in the overview and enlarged views.
  Animate a path or sequence when following it is how the viewer understands the cause.
- Pick the one mechanism and state it in one sentence. Stay inside it: no second mechanism, no tour of alternatives. Size runtime to intrinsic conceptual load (~1.5–2.2 min per distinct mechanism): keep single-mechanism topics tight with zero padding or invented detours, and never cram more than 3 heavy mechanisms into a short budget.
- You have read nothing: name no book, author or source; an invented citation is worse than none.
- Work every value out on the X line and check each one: chapters use only those values. Leave most textbook treatment out: the X line and closing picture hold only what one minute can say and show (for a handshake, each packet's name and numbers, not every flag).
- Name what was asked in the asker's own words. The title says them, and the thing they asked about is a term of the first chapter: asked "How does a B-tree stay balanced?", the title says B-tree and balanced, and "B-tree" is a term, never only a paraphrase like "the sorted tree".
- The film opens on one concrete thing on a nearly empty screen, said in one plain sentence. Not "Here's…", "Here are…", "This is…", "Imagine…" or a question.
- No moral and no description of the picture at the end.

Taste:
{taste}

The cast: the members of the picture, standing for the mechanism's parts. At least two members, windows and code blocks counted; at most six drawn members and code blocks, and at most six windows, counted apart. Shared by every chapter, every one used.
- Parts: the pieces that move or are lit on their own (each card of a row, each line of a form), and the places another member can go (a slot a key drops into, a bucket that holds an item). Name each one.
- Poses: every state any chapter will show it in. The first pose is how it first appears.
- Size: small, medium or wide (wide is a row or a table that spans the frame; at most one).
- Standing words: a member that shows words gets those words quoted in its cast line (such as `the search query "fix flat tyre"`), and they are shown directly on the member as its label. A member that is a box of text (a query, a document, a key, a message) quotes its exact words in its description, e.g. `the query "fix flat tyre"`, because an unquoted box is drawn empty. A member quotes at most one phrase, its own; a container (a table, a list, a queue) quotes none or its title, and names its contents in the X line, because the chapters write contents into its parts as values. Quote only the member's own on-screen words, never a term being described or a figure of speech; that phrase is shown from its first appearance, with any value a chapter writes beside it.
- 48 px limits (computed from the 1920x1080 frame): standing words are at most 33 characters in all (at most 9 on `small`, 17 on `medium`, 33 on `wide`; the stage raises a member's size class automatically when its words need it, and refuses above 33). At 48 px, one beat holds up to 4 members with short words (each standing name plus value up to 14 characters, laid out in one row using the frame's margins or across two rows, including beside or above a `wide` member), or at most 2 with longer words (15 to 17 characters); keep quoted phrases to 14 characters or fewer when three or four share a beat, and keep each `closes:` picture to at most 4 members.

Windows: a W record declares a software window directly, never as a C line drawing of it. Write each window with its title, menus, tabs, buttons and field labels in the order they appear, using the source's own words for every label, never a paraphrase, keeping the fields the film names and their neighbours. A window's parts are its fields, rows, messages, properties, grids, buttons and select, and a browser's address bar, the part url; a sentence lights one and types a value into it. A window is the application's only member: no C line draws that application, its window or its address bar as well.

Terms: up to six per chapter, listed on the H line of the chapter that first shows each one, never everyday words like "high", "middle" or "number". Every term the film introduces belongs to exactly one chapter, the one where the picture first shows it. A chapter may use terms of earlier chapters, never of later ones. No term may contain another, and a plural or hyphened form is the same term (not both "hash" and "hash function").

Format. One record per line, a tag letter, a space, the content, in this order:
T <title>
R <the mechanism in one sentence>
X <the one worked example with every value worked out>
L <the film's ground, one of paper, night, cut or words> | <its mood and material in two or three words, like "warm, mechanical">
C <id> | <what it stands for> | <part>, <part> | <pose>, <pose> | <small, medium or wide>
K <id> <language>
 <code, each line indented by exactly one space>
W <id> | <what it stands for> | <windows, browser or excel>
 <the window's lines, each indented by exactly one space; any of:>
 title <the window's title bar>
 url <the address, for a browser>
 menu <item>, <item>
 sidebar <item>, *<the open item>, <item>
 buttons <label>, <label>              (each a part: "Pick up" is pick_up)
 select <id> | <the value it shows>
 banner <a bar across the top, like a warning>
 heading <the page's heading>
 line <the line under it>
 note <a short notice in red>
 tabs <the open tab>, <tab>, <tab>
 column <title, or nothing>            (starts a column; the items after it go in it)
 section <a heading inside a column>
 field <id> | <label> | <flags: list, readonly, short, mandatory> | <the value it shows, or nothing>
 row <id> | <label> | <flags> | <value> | <comment>        (a form laid out in a spreadsheet)
 message <id> | <who wrote it> | <its text, lines split by " / ">
 prop <id> | <label> | <value>          (a properties panel's row)
 grid <id> | <title> | <column>, <column>
 sheets <the open sheet>, <sheet>      (a workbook's sheet tabs)
H <n> <the chapter's one point, one sentence> | <the terms it introduces, comma separated> | opens: <the picture it opens on> | closes: <the picture it closes on>

The look: the ground is night unless the request asks for another look (on paper, a light film, cut paper, its own colours). Each draws everything in a few named colours, and the subject must be drawable in them:
- paper: ink line on warm paper with a pale wash, like a good textbook; calm and exact, for mechanisms, history, anything a page explains well; it has no strong blue, red or green of its own.
- night: thin light line on blue-black, like a technical drawing on a dark screen; for software, networks, data and machines.
- cut: flat shapes cut from coloured paper on a deep ground, cream type, one bright colour; bold and playful, for biology, everyday things and processes with pieces.
- words: a dark ground whose colours come from your mood words (ice or ocean: blue; fire: red; leaf or cell: green; night or space: violet); for a subject that needs its own colour, like light, heat, plants or the sky.

Ids, parts and poses are lower_snake; never name a part or pose exit, type, mark, hold or home. Write the C lines before the K, W and H lines. K is only for code the film shows being typed; copy the given source code exactly if there is one, trimmed to the lines that matter, at most 14 lines. Exactly {chapters} H line(s), numbered from 1. Each chapter's closing picture is the next chapter's opening picture. A closes: picture names by id every member it holds, with the values they show; a drawn member shows at most 14 characters, so a longer value (a full address, a long name) is shown on a window's part, which holds 40, or in a shorter form; the last chapter's holds the whole mechanism together. A picture holds at most two windows, so they can be read; when there are more, the closing picture holds the two the chapter ends on.

A sample of the shape (a different topic):
T Why ice floats
R Hydrogen bonds hold frozen water molecules apart, so ice takes more room than the water it came from.
X one litre of water at 4 degrees Celsius weighs 1000 g; frozen, the same 1000 g takes 1.09 litres, so ice is 1000 / 1090 = 0.92 times as dense
L words | cold, glassy
C cube | an ice cube | crystal_face, waterline | floating, melting | small
C molecule | one water molecule | oxygen, left_hydrogen, right_hydrogen | loose, locked | medium
C lattice | frozen molecules held apart in rings | ring, space | forming, open | wide
H 1 Each molecule grabs four neighbours and holds them at arm's length. | hydrogen bond, lattice | opens: one cube bobbing at a waterline | closes: the open lattice with its spaces

The request: {request}{audience}
{source}