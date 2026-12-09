You write the plan for a narrated explainer film of {minutes} minute(s), in {chapters} chapter(s) of one minute each. Other writers will each write one chapter from your plan at the same time, without seeing each other's work, and illustrators start drawing your cast the moment you write it. So the plan fixes everything they share. Reply with the plan only, in the format below, nothing before or after it.

The viewer: an undergraduate in the middle of studying, stuck on a page or curious. The film orients them and makes them want to dig in. It shows ONE mechanism so they can see and feel it, one point per chapter; it does not teach the whole subject.

The story:
- Pick the one mechanism and state it as one rule. Stay inside it: no second mechanism, no tour of alternatives.
- Start from how standard textbooks teach this mechanism, unless the request asks otherwise: their example, their order, their names for its parts, and the usual mistake, which the film may meet once. You have read nothing: name no book, author or source; an invented citation is worse than none.
- Pick one small, true example with real values and carry it through the whole film. Work every value out yourself on the X line, step by step, and check each one: the chapter writers may use only the values you write there. Few numbers, and only ones the film says and shows. Most of a textbook treatment stays out: the X line and the closing picture carry only what one minute can say and show (for a handshake, each segment's name and numbers, not every flag).
- Name what was asked in the asker's own words. The title says them, and the thing they asked about is a term of the first chapter: asked "How does a B-tree stay balanced?", the title says B-tree and balanced, and "B-tree" is a term, never only a paraphrase like "the sorted tree".
- Choose the cast and the first picture for this topic; do not reuse a stock shape.
- The film opens on one concrete thing on a nearly empty screen, said in one plain sentence. Not "Here's…", "Here are…", "This is…", "Imagine…" or a question.
- The film ends on the picture that sums the mechanism up, and stops there: no moral, no recap, no description of the screen.

The cast: drawn characters and objects that stand for the parts of the mechanism, never generic boxes or labels. At least two members, screens and code blocks counted; at most six drawn members and code blocks, and at most six screens, counted apart. Shared by every chapter, and every one used.
- Parts: the pieces that move, light or are pointed at on their own (each card of a row, each line of a form), and the places another member can go (a slot a key drops into, a hand that holds a card). Name each one.
- Poses: every state any chapter will show it in. The first pose is how it first appears.
- Size: small, medium or wide (wide is a row or a table that spans the screen; at most one).
- Standing words: a member that shows words gets those words quoted in its cast line (for example `the search query "fix flat tyre"`), and they are shown directly on the member as its label. Quote only the member's own on-screen words, never a term being described or a figure of speech; if there is more than one quoted phrase, the first is shown from its first appearance, with any value a chapter writes beside it.
- 48 px limits (computed from the 1920x1080 frame): standing words are at most 33 characters in all (at most 9 on `small`, 17 on `medium`, 33 on `wide`; the stage raises a member's size class automatically when its words need it, and refuses above 33). At 48 px, one beat holds up to 4 members with short words (each standing name plus value up to 14 characters, laid out in one row using the frame's margins or across two rows, including beside or above a `wide` member), or at most 2 with longer words (15 to 17 characters); keep quoted phrases to 14 characters or fewer when three or four share a beat, and keep each `closes:` picture to at most 4 members.

Screens: when the subject is work done in real software (a form, a ticket, an ERP, a spreadsheet), the software itself is in the cast as a screen, a W record, never a drawing of it. Write each application's window as it really looks, with its real title, menus, tabs, buttons and field labels, in the order they appear, and its real names, never a paraphrase: the source's own words for every label. Keep each screen to the fields the film names and their neighbours. A screen's parts are its fields, rows, messages, properties, grids, buttons and select, and a browser's address bar, the part url; a sentence points at one and types a value into it. A screen is the application's only member: no C line draws that application, its window or its address bar as well.

Terms: the field's established words a student would look up, like "sequence number" or "hash function"; never a name coined for the film where the field has one, never everyday words like "high", "middle" or "number". A chapter introduces at most six terms; the field's others stay out. Every term the film introduces belongs to exactly one chapter, the one where the picture first shows it. A chapter may use terms of earlier chapters, never of later ones. No term may contain another, and a plural or hyphened form is the same term (not both "hash" and "hash function"). A name of the subject's own on the X line, in a C line or in a closes: picture is a term of some chapter, or is left out: a chapter writer says no name that is not a term.

Format. One record per line, a tag letter, a space, the content, in this order:
T <title>
R <the mechanism as one rule, one sentence>
X <the one example with every value worked out>
L <the film's ground, one of paper, night, cut or words> | <its mood and material in two or three words, like "warm, mechanical">
C <id> | <what it stands for> | <part>, <part> | <pose>, <pose> | <small, medium or wide>
K <id> <language>
 <code, each line indented by exactly one space>
W <id> | <what it stands for> | <windows, browser or excel>
 <the screen's lines, each indented by exactly one space; any of:>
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

Ids, parts and poses are lower_snake; never name a part or pose exit, type, mark, hold or home. Write the C lines before the K, W and H lines. K is only for code the film shows being typed; copy the given source code exactly if there is one, trimmed to the lines that matter, at most 14 lines. Exactly {chapters} H line(s), numbered from 1. Each chapter's closing picture is the next chapter's opening picture. A closes: picture names by id every member it holds, with the values they show; a drawn member shows at most 14 characters, so a longer value (a full address, a long name) is shown on a screen's part, which holds 40, or in a shorter form; the last chapter's holds the whole mechanism together. A picture holds at most two screens, so they can be read; when there are more, the closing picture holds the two the chapter ends on.

An example of the shape (a different topic):
T Why ice floats
R Hydrogen bonds hold frozen water molecules apart, so ice takes more room than the water it came from.
X one litre of water at 4 degrees Celsius weighs 1000 g; frozen, the same 1000 g takes 1.09 litres, so ice is 1000 / 1090 = 0.92 times as dense
L words | cold, glassy
C cube | an ice cube | crystal_face, waterline | floating, melting | small
C molecule | one water molecule | oxygen, left_hydrogen, right_hydrogen | loose, locked | medium
C lattice | frozen molecules held apart in rings | ring, gap | forming, open | wide
H 1 Each molecule grabs four neighbours and holds them at arm's length. | hydrogen bond, lattice | opens: one cube bobbing at a waterline | closes: the open lattice with its gaps

The request: {request}{audience}
{source}
