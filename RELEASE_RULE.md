# When a draft may go out

**A draft waits if a fact it lists has changed and its writer had not read the change before writing.
A draft with no list waits on everything its writer had opened or saved in that conversation. A
change to something read but not listed only brings a warning.**

This page is the promise to the owner. If the code disagrees with it, one of them is wrong. The page
changes only when the owner decides so.

## The promise for LeanAgent

- **Stops.** You cannot approve a draft when a fact it lists has changed, or a fact behind one of those,
  or behind the draft it replaces. It stays stopped until the assistant reads the change and then, in a
  later reply, does the draft again. With no list, everything opened or saved in that job counts. If one
  reply both saves a draft with no list and changes a fact the job had opened or saved, the draft
  waits for a later reply, whichever came first.
- **Only warns.** Something the assistant had opened or saved in that job has changed, but the draft, or a
  note behind it, did not list it. You see the old and new words in `drafts` and when you approve,
  and you can still approve. The warning cannot tell a forgotten fact from one that does not matter.
- **Says nothing.** See "What it does not catch". Approving also does not ask who the draft is for, so
  check that yourself if it is based on something private.

## The promise for Claude connected directly

- **Marks, but does not stop.** There is no approval step. When anything Claude had opened or saved in a
  conversation changes, what it saved there afterwards shows as on hold in memory. Text that is only in
  the chat, or copied elsewhere, is not covered.
- **No lists, so no lesser warning.** Unrelated work from the same conversation is marked too.
- **Clearing the mark** takes Claude opening the change and saving again, sometimes twice.
- **Exception: a late save.** If Claude saved the correction itself and has since opened it, an old text
  that arrives after that counts as current.
- **No promise** if Claude can reach the memory file itself, for example with shell commands, or for
  what it read before the conversation came back under a new id.

## An example, with LeanAgent

A quote lists a freight fee of 4. A dispatch note, "pallets leave dock 2 Tuesday", comes with a list that
leaves out the fee. The owner changes the fee to 5.

| Draft | What happens |
| --- | --- |
| The quote at 4, also if it is sent again or was written before the 5 was read and saved after | Waits |
| A quote at 5, or "Buy from Northfield" unchanged, done again after reading the 5 | May go out |
| The dispatch note, if its writer had read the fee | May go out, with a warning |
| The dispatch note, if its writer never read the fee | May go out |
| A quote at 4 that forgot to list the fee it had read | **May go out, with the same warning** |

## The details

1. **Behind** a fact or draft is whatever it was based on in turn, however far back.
2. **Changed** means replaced or withdrawn. If a correction is itself taken back, the earlier fact stands.
3. **Rewording a draft changes no fact.** Only its newest version may go out, but work based on the older
   wording does not wait.
4. **Not enough to free a draft:** sending it again, rewording it, reconnecting, or somebody else
   reading the change.
5. **Who may see it.** A draft is as private as everything its writer had read, listed or not, unless the
   owner opens it up. A program that names the readers is refused if one of them may not see it. If a
   new version is more private than the old, work based on the old one waits.
6. **The check happens as the draft goes out.** An earlier approval does not count.
7. **Nothing else makes a draft wait.**

## What it does not catch

- A change nobody recorded, such as one only mentioned in chat, or saved without saying what it replaces.
- A fact only seen in search results, not opened, unless the draft lists it.
- A new fact saved after the draft in the same reply, if the draft has no list. When that fact changes
  later, the draft does not wait and no warning shows.
- A fact that a note from another job left off its list, if the reply that saves the draft changes that
  fact first. No warning shows.
- A mistake fixed only in a draft. Work that copied it is not told.
- A draft that lists the right fact and gets it wrong. Reading it is still the owner's job.
