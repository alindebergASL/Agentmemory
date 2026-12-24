# When a draft may go out

**A draft waits if a fact it lists has changed and its writer had not read the change before writing.
A draft with no list waits on everything its writer had opened or saved in that conversation. If
a draft leaves a fact off its list, nothing stops it when that fact changes, and the owner is not told.**

This page is the promise to the owner. If the code disagrees with it, one of them is wrong. The page
changes only when the owner decides so.

## The promise for LeanAgent

- **Stops.** You cannot approve a draft when a fact it lists has changed, or a fact behind one of those,
  or behind the draft it replaces. It stays stopped until the assistant reads the change and then, in a
  later reply, does the draft again, naming the draft it replaces and, if it gives a list, listing the
  change. The same words without that stay stopped. Different words that name no earlier draft are a new
  draft, judged by what that one lists. With no list, everything opened or saved in that job counts. If
  one reply both saves a draft with no list and changes a fact, the draft waits for a later reply,
  whichever came first.
- **Asks about your corrections.** If you tell the assistant that something you saved has changed, it can't
  change your entry itself. It asks you to say yes or no, and your entry stands until you do. Approving a
  draft that lists your entry, or has no list and had read it, shows you the question first. You can
  still approve the draft as it is, with the second command it prints.
- **Says nothing.** See "What it does not catch". Approving also does not ask who the draft is for, so
  check that yourself if it is based on something private.

## The promise for Claude connected directly

- **Marks, but does not stop.** There is no approval step. When anything Claude had opened or saved in a
  conversation changes, what it saved there afterwards shows as on hold in memory. Text that is only in
  the chat, or copied elsewhere, is not covered.
- **No lists.** Unrelated work from the same conversation is marked too.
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
| A quote at 5, or "Buy from Northfield" unchanged, done again after reading the 5, naming the old quote and listing the 5 | May go out |
| "Buy from Northfield" unchanged, done again after reading the 5, without naming the old quote | Waits |
| The dispatch note, whether or not its writer had read the fee | May go out |
| A quote at 4 that forgot to list the fee it had read | **May go out, and you are not told** |

## The details

1. **Behind** a fact or draft is whatever it was based on in turn, however far back.
2. **Changed** means replaced or withdrawn. If a correction is itself taken back, the earlier fact stands.
3. **Rewording a draft changes no fact.** Only its newest version may go out, but work based on the older
   wording does not wait.
4. **Not enough to free a draft:** sending it again, rewording it without reading the change,
   reconnecting, or somebody else reading the change.
5. **Who may see it.** A draft is as private as everything its writer had read, listed or not, unless the
   owner opens it up. A program that names the readers is refused if one of them may not see it. If a
   new version is more private than the old, work based on the old one waits.
6. **The check happens as the draft goes out.** An earlier approval does not count.
7. **Only you can change a fact you saved.** Until you do, it stands, and drafts based on it may go out. If
   the assistant tries to replace it, LeanAgent asks you. If it tries to take it back, it is refused, and
   LeanAgent lists that at the end of the job. Claude connected directly is refused both.
8. **Nothing else makes a draft wait.**

## What it does not catch

- **A fact the assistant used and forgot to list.** The draft can go out, also while a question about that
  fact is waiting for you. If the assistant had opened or saved the fact and it changed before the draft was
  written, the assistant is told and asked to check, unless it may not see the change. In every other case
  nobody is told: the fact changed later, was only seen in a search or on the page of open items, or was used
  in a meeting's agenda.
- A new line in a file, even one that says an older line is wrong. It stops only a draft that lists the whole
  file or has no list.
- The time of a meeting. If you move it, check the notes and the agenda that name the old time.
- Time passing. A draft that says 'by tomorrow' can still go out weeks later.
- A change nobody recorded, such as one you mention that the assistant does not ask you about, or one saved
  without saying what it replaces.
- A correction that is taken back and then entered again. Until the new value is saved as replacing the
  earlier fact, the earlier fact stands, and an old draft may go out without a question.
- A fact only seen in search results, not opened, unless the draft lists it.
- A mistake fixed only in a draft. Work that copied it is not told.
- A draft that lists the right fact and gets it wrong. Reading it is still the owner's job.
