# Lessons learned

**Entry rule.** A lesson enters this table only if it can be phrased as a
question or a step that would also help on three unlike boards, for example a
motor power stage, a battery radio sensor and a low-noise amplifier. Say how, in
one line per board, when you propose it. Everything else stays in the project's
`docs/retrospective.md` or `docs/parts/<mpn>.md`. A new row replaces or sharpens
an old one where it can.

Basis so far: five boards, not all of them built, and three foreign kinds of
board worked to gate 2 on paper by testers. **Fields that
`domain-notes.md` marks as not tried have not tested these steps.**

## Asked too late, or not at all

| What failed in the process | How it showed | Caught now by |
|---|---|---|
| Something unknown was filled with something plausible | a connector was designed for a far end nobody had named | stop questions, gate 1 |
| A consequence was not written beside an assumption | wrong assumptions surfaced one by one, each with rework | assumption with consequence and gate; scaled sketch |
| Mechanics came after the electrical design | height, fixings and rests ruled out chosen parts | mechanical inputs before any part; profile |
| The hardest question met the design where the gates happened to reach it | the front end was redesigned at the end of gate 2 | risk first (`method.md` 2) |
| "Safety analysis declined" was read as "nothing to check" | energy from the load reached the supply; a fuse covered none of its faults | single-fault table, always |
| A load was supplied without its load list | voltage at the far end below the minimum | `leaves`, rail table |
| A requirement had two readings | one indication in total or per channel | question list; owner's words, dated |

## Claimed without evidence

| What failed in the process | How it showed | Caught now by |
|---|---|---|
| "There is none" after a search in a field that was mostly empty | the circuit was changed; matching parts existed | negative claims (`method.md` 6) |
| A name was taken for a function | the pin existed, the mode or the driver did not | `driver`, `needs`; driver support named with version |
| Figures were used outside their condition | thermal resistance of another copper; limits of another maker's part; error without a sign | conditions in the deep read; `C-nn` rules |
| Limits in side chapters were not read | the reference circuit was right, an operating state was not | deep read by part questions |
| One range was checked, not all states | a pin above its maximum at normal supply; a start pin held between the levels by a neighbour in reset | absolute-maximum table; `driver` |
| A default of this skill was taken as a fact about the board | temperature range, empty edge, length matching nobody needed | default, derivation and "does not hold when" in SKILL.md; register |
| The same reading confirmed itself | a wrong dimension and the model drawn from it agreed | second source; measure the part in hand |
| An audit finding was accepted as true | fixes for limits that did not exist | premises checked first, declined with numbers |

| A planned measurement was taken as proof | a meter whose own resistance pulled the measured node down | `test`: does the instrument suit the claim |
| "Nothing is assumed" was read as "nothing is calculated" | a stage that makes heat on purpose had no limit at all | air temperature it holds at, as a result |

## Solved on the wrong level

| What failed in the process | How it showed | Caught now by |
|---|---|---|
| More rounds with other weights | hours without a measurable gain | dead-end rule (`method.md` 8) |
| Only parts were moved | crossings stayed, though pins, contacts and rotations were free | freedom of connection, before placement is judged |
| Closeness was derived from the number of wires | short connections became long, long ones short | blocks by sensitivity, limits pad to pad |
| The narrowest pad set the width of a whole path | voltage drop and heat in a thin track | resistance budget per path |
| A mirrored copy was taken as equal | its distances differed | each copy is measured |
| Too many rules for the tool | connections stayed open | few rules in, many checks out |

## Checks that did not check

| What failed in the process | How it showed | Caught now by |
|---|---|---|
| A step died silently, the next one judged the old file | "0 violations" | verify the edit in the file |
| A check skipped what it did not know | poor pad exits, unused pads, dead rules passed | negative control; "not checked" printed; comparisons counted |
| A box was ticked instead of measured | a distance claimed for four revisions was three times as long | register `evidence`, `block_check.py` |
| A sign-off was carried to the next revision | the value had tripled after a re-route | the audit measures again |
| The board was checked, not the export | drills beside their pads; parts missing in the placement file | fab-file check; one origin; ranges expanded |
| A candidate was recommended on some of the checks | caps fed through vias only | every check before a recommendation |
| A script was tried on one kind of board only | it stopped on another layer count | one run per board type it claims |

## Drift and production

| What failed in the process | How it showed | Caught now by |
|---|---|---|
| A value stood in several documents | old numbers survived a change | `key-values.md`, stale-value lint |
| Tables of others were trusted | parts turned or off centre in the order preview | offsets unconfirmed until a preview; placement by pad centre |
| The audit came after the tag | extra releases | audit of the release candidate first |
| Generator and board went separate ways | regeneration would have undone work | same change in both, clean diff before a tag |
