# When a draft may go out

**A draft may go out only if its writer had read the newest version of every fact it uses before
writing it, and everyone who gets it may see what went into it. If that cannot be shown, it waits.**

This page is the promise to the owner, not a description of the code. If the two disagree, one of them
is wrong. The page changes only when the owner decides so.

## An example

A quote uses a freight fee of 4. A dispatch note, "pallets leave dock 2 Tuesday", does not use the
fee. The owner changes the fee to 5.

| Draft | What happens |
| --- | --- |
| The quote at 4 | Waits |
| The same save sent again, even after someone read the 5 | Waits |
| A quote at 4 written before the 5 was read, but saved after | Waits |
| A quote at 5, written after reading the 5 | May go out |
| "Buy from Northfield", looked at again after reading the 5 and left as it was | May go out |
| The dispatch note, even from the same conversation | May go out |

The owner gets one notice: which draft waits, that the fee went from 4 to 5, and what to look at again.
It does not mention the dispatch note. If the note's writer had read the fee, the owner sees a short
warning when about to send the note, and can still send it.

## The details

1. **Facts it uses** include those behind any other work it is based on. The draft has to come with a
   list of them. Without one, everything opened or saved in that conversation counts as used.
   If something its writer had read but did not list has changed since, the owner is warned as the draft
   goes out. The warning names the change and never blocks.
2. **Newest version.** A fact is out of date once it is replaced or withdrawn. If a correction is itself
   taken back, the earlier fact is the newest again.
3. **Rewording a draft changes no fact.** Only its newest version may go out, but work based on the older
   wording does not wait.
4. **Freeing a waiting draft** takes someone who reads the change and then looks at the draft again. The
   words may stay the same. Sending it again, rewording it, reconnecting, or somebody else reading
   the change is not enough.
5. **Who may see it.** A draft is as private as everything its writer had read, used or not, unless the
   owner opens it up. If a new version is more private than the old, work based on the old one waits.
6. **The check happens as the draft goes out.** An earlier approval does not count.
7. **Nothing else makes a draft wait.**

## Who can keep this promise

Memory sees what it showed and what was saved. It cannot see when a text was written, or why. The
program running the assistant has to tell it.

| Program | Promise |
| --- | --- |
| LeanAgent | The whole rule. It knows what the model had read before each reply, and has to pass that on. |
| Claude connected directly | Out-of-date work waits, and so does some good work, because nothing can tell a second look from a repeat. No promise if it can open the memory file itself, for example with shell commands. |

## What it does not catch

- A change nobody recorded, such as one only mentioned in chat, or saved without saying what it replaces.
- A draft whose list leaves out a fact it used. If that fact changes, there is only the warning.
- A mistake fixed only in a draft. Work that copied it is not told.
- A draft that gets a current fact wrong, or a second look that was careless. Reading it is still the
  owner's job.
