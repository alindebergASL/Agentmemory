# When a draft may go out

**A draft may go out only if nothing behind it has changed without its writer seeing the change, and
everyone who will get it is allowed to see what is behind it. If memory cannot tell, the draft waits.**

This page is the rule. If the code or a test disagrees with it, one of them is wrong, and the page
is changed only on purpose.

## What that means

1. **Behind it** is everything the writer had opened or saved in that job before writing, used or not,
   and everything behind those entries in turn. Memory cannot tell which ones mattered, so all count.
2. **Changed** means replaced or withdrawn. If a correction is itself withdrawn, the earlier fact
   stands again, as if the correction had never been made.
3. **Rewording a draft changes no fact.** Only the newest version may go out, but work based on the
   older version does not wait because of the new wording.
4. **A waiting draft is freed in one way,** unless the change is taken back: someone opens what
   changed, then saves a new version. The words may stay the same. Sending the old save again,
   rewording it, reconnecting, or somebody else reading the change does not free it.
5. **Allowed to see** follows the same trail. A draft is as private as everything behind it taken
   together, unless the owner opens that draft up. If a new version of a draft is more private than the
   old one, work based on the old one waits.
6. **The check happens as the draft goes out,** not earlier. An approval given before a change does not count.
7. **Nothing else makes a draft wait.** A change to something its writer never saw does not.

## What memory can and cannot know

Memory knows what it showed, what was saved, in what order, and on which connection. It does not know
when a text was written, what the writer used, or anything said outside it. So a change counts as
seen only if memory showed it to that connection, or that connection saved it, before the draft came in.

## What each kind of program can be promised

| Program | Promise |
| --- | --- |
| LeanAgent, or any program that waits for each answer | The whole rule. |
| Several programs sharing one job | The whole rule. Each is judged by what it saw itself, and a change made by one makes the others' drafts wait. |
| Claude connected directly | The same safety, with more waiting: its calls can overlap, so it must open even its own corrections, and it cannot say which entries are drafts. No promise if it can reach the memory file, for example through a shell. |
| A program that says it waits for each answer but does not | None. |

## What the rule does not catch

- **A change nobody recorded,** such as a correction only mentioned in chat, or a new fact saved
  without saying which one it replaces.
- **A mistake fixed only in a draft.** Work that copied the mistake is not told.
- **A draft based on a search result that was never opened.** Results are for finding, not for relying on.
- **An old text saved late.** If the writer has since opened the correction, memory takes the text as new.
- **A draft that misstates a current fact.** The rule checks that facts are current, not that they were
  used correctly. Reading the draft is still the owner's job.
