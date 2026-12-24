# Agent Memory

A small memory that any assistant can use. It is one log that is never edited, two kinds of
link, and four commands.

- **Rests on** is recorded by the code when an assistant opens an entry and then writes something.
- **Replaces** is recorded when an entry takes over from an older one.

Whether an entry is current, replaced or on hold is worked out from those links on every read.
There are no summaries, no background jobs and no model inside.

## Connect it to Claude on your computer

Install it once with [uv](https://docs.astral.sh/uv/getting-started/installation/), which also
brings a suitable Python:

```sh
uv tool install --managed-python "agent-memory[mcp] @ git+https://github.com/alindebergASL/Agentmemory"
agent-memory memory.db connect
```

`connect` starts the memory in the current folder if there is none, lets an assistant named `claude`
use it, and prints two things to copy: one command for Claude Code, and one block of settings for
Claude Desktop. If the Desktop settings already have an `mcpServers` part, add `memory` inside it
instead of a second one. Both apps can share the file. Then tell it something as yourself, and ask Claude
about it in a new conversation:

```sh
agent-memory memory.db add "The office printer is called Gerald"
```

Claude is told how to use the memory by [100 words](agent_memory/instructions.txt) that the server
sends. If an app does not pass them on, paste them into your instructions for Claude there.

## Use it with other assistants

Python 3.11 or later, with SQLite 3.42 or later behind it. The library and the owner's commands need
nothing else; serving assistants over MCP needs the `mcp` extra. From a copy of this repository:

```sh
pip install '.[mcp]'
agent-memory work.db init
agent-memory work.db allow purchasing plan quotes     # an assistant, and the labels it may see
agent-memory work.db allow logistics plan
agent-memory work.db add "Plan: 10 units in 2 shipments" --label plan
agent-memory work.db serve purchasing                 # one assistant, over MCP
```

Point any MCP client at the `serve` command. From Python:

```python
from agent_memory import INSTRUCTIONS, TOOLS, Memory, run

session = Memory("work.db").session("purchasing")
run(session, "find", {"words": "shipments"})   # the text to hand back to the model
```

`INSTRUCTIONS` is everything the model is told, the same 100 words.
`TOOLS` describes the four commands in the form most model APIs take.

## What the code enforces

| Rule | How |
| --- | --- |
| Access | An entry is visible only to assistants with all of its labels. Hidden and missing entries get the same answer, and numbers are random, so gaps say nothing. |
| Limits travel | Whatever a job writes inherits the labels of everything it opened or found, and of what it replaces. Neighbours, suggestions and held work are listed without their words when showing them would add a limit. The owner can `widen` one entry. |
| Holds | When a source is replaced or withdrawn, everything resting on it is on hold, however far down. A hold clears when someone opens the change and then writes a version that replaces the held one. Replacing a held entry, or opening it and copying it, does not clear it unless the change was read before the new version was written. A job knows the changes it saved itself. |
| Saving again | The same words from the same job are taken as the same save, sent twice: they give back the first entry, on hold or not. To say after a second look that they still stand, save them as replacing the first. |
| Drafts | A program can mark an entry as a draft with `session.add(text, draft=True)`. A newer draft in its place is not a new fact, so it puts nothing else on hold, unless it has a limit the older one did not. A changed fact under it still does, and so does anything but a draft that replaces it. |
| Listed facts | `uses=[...]` names the entries a draft or note is based on. Then only those, and what it replaces, can put it on hold. `unlisted_changes(number)` gives the changes to anything else its writer had read, and so does `release(number, warn=...)`. They stop nothing. Without a list, everything opened or saved in the job counts. |
| The owner's word | No assistant can write as the owner, or replace or withdraw an owner entry. |
| Questions | An experiment, off by default. With `memory.session(..., asks=True)`, an assistant that tries to replace an owner entry leaves a question instead. The entry stands until `owner.answer(number, yes)`. Yes makes the new words the owner's entry, and no takes them back; either way, work resting on what was wrong goes on hold. `owner.hinges_on(number)` gives the open questions an entry depends on. After a yes, links to the new entry are added to work that had already read the same words. |
| History | The database refuses edits and deletes. An entry's links never change either: saving the same text again with something new to say makes a new entry that replaces the first. `open` shows the owner what an entry said, who wrote it and what replaced it. |
| Erasing | `erase` first lists everything that rests on the entry or repeats its words, and does nothing until each is put under `--also` or `--keep`. The words then leave the database file. A job that opened or wrote the entry can save nothing more. |

Cards from `find` never show a whole entry, because only opening one records that work rests on it.

What the owner is promised about drafts is on [one page](RELEASE_RULE.md). It is
checked by `tests/test_release_rule.py`.

Programs that act on an entry should do it inside `session.release(number, to=[...])`. That checks
again that it is current and that the readers may see it, and nothing can change until it finishes.
Keep the block short and put no `await` in it: until it ends, other tasks on the same event loop that
use the same `Memory` are refused.

## Limits

- **Keep the file out of an assistant's reach.** Someone who can open the file, or run the owner's
  commands, is not bound by the rules. An assistant that can run shell commands should reach
  memory through a server running as another user, for example with `sudo -u memory` allowed for
  that one exact `serve` command, or in a container.
- Claude Code can run shell commands, so connected as above it could go around the rules. That is
  fine for trying it out with nothing private in it, not for keeping one assistant's work from another.
- The code knows what an assistant was shown *in this job*, so each conversation is its own job. Do
  not carry text between them outside the memory. The server recognises any app that sends Claude's
  conversation id (`com.anthropic/session`) with each call, and a Claude Code session by the id it
  starts with. With other apps, one run of the server is one job: chats that share it share links and
  limits, so more goes on hold than should, and a restart in mid-conversation loses them. If you start
  the server yourself, `--job` names the conversation.
- **Go back to a Claude Code conversation with `claude --resume` and its id.** `claude --continue`, and
  choosing from the list, can bring the conversation back under a new id. Claude then still knows what
  it read, but what it saves loses those links and limits. Forking does the same, and `/clear` may keep
  the old ones.
- Anything added with the owner's command line counts as the owner's word, instructions included. Give
  email and other people's text to an assistant's session, such as one named `mail`, instead.
- Work based only on a card inherits its limits but does not go on hold with it. That includes words
  copied from the card of a held entry, unless the new entry is saved as replacing it.
- The links cannot tell which opened entry was really used, unless the writer lists them. In a long
  conversation, an unrelated note saved after opening a fact goes on hold when that fact changes. With a
  list, a fact left off it does not hold the draft; `unlisted_changes` still reports it.
- Memory knows when an entry was saved, not when it was written. Give each connection its own session. If
  a model can ask for several calls in one reply, carry them out inside `with session.reply():`, so
  that what one of them opens or changes does not count as read by the others, whichever comes first.
  They are saved as a whole when the block ends, or not at all if it raises, so a stop partway leaves no
  half correction. Check the answers inside it: if something was taken back and its replacement was
  refused, raise.
  All the new facts of one reply, and all it changes, count for everything else it saved, in any order. So
  two unrelated notes saved together without lists each go on hold when the other changes. What was saved by a version
  without this rule stays as it was, and a program that still runs such a version does not apply it.
- With Claude connected as above, nothing shows what it had read when it wrote something. A change made
  elsewhere and opened in the conversation clears a hold only at a second look: Claude saves, is told that the
  entry is on hold, and saves again as replacing it. So a rewrite after a correction takes two saves,
  or three if the first only gave back an earlier entry. From Python, ask for the same with
  `session(..., in_order=False)`. There, a change the job made itself counts once the job has opened it, so
  an old text that arrives after that still slips through.
- Taking back a correction in one reply and saving a new one in the next leaves the earlier fact standing in
  between, and drafts based on it can go out. Replacing the correction directly avoids that.
- A mistake put right in one draft, with no fact saved about it, does not put work that copied it on hold.
- The four commands do not mark drafts, so with Claude connected as above every entry counts as a fact.
- A new entry that matters to finished work but replaces nothing does not put that work on hold.
- A replacement hidden from a reader still shows that something changed, without saying what.
- Holds depend on someone recording that a fact was replaced. `add` answers with the five closest
  entries to prompt for it. Only one small trial with a model has been made, on made-up jobs.
- To copy a memory, stop the servers first. While it is in use, the newest entries may still be in
  the `-wal` file beside it.
- Search matches words, not meanings. In writing without spaces between words, such as Japanese, a
  whole unbroken run counts as one word. Its ranking counts hidden entries too, so the order of results
  can hint that a word appears in one. It never shows which entry or what it says.
- Erasing finds repeated wording and recorded links, not a loose retelling elsewhere. It does not
  reach backups or copies of the file, or stop a job that saw only the card of the erased entry. Where
  chats share one run of the server, one that knew the entry stops them all from saving until the server
  is restarted.

## Before hosting it online

Claude on the web and on a phone can only reach a server on the internet. Nothing here does that yet.
What would have to change:

- **Who is calling** is a name on the command line. A hosted server must take it from a sign-in.
- **The conversation** must come with every call, because hosted servers keep nothing between calls.
  Claude's apps send an id, but not always, so a call without one needs a safe answer.
- **The owner's commands** work on the file directly, so the owner needs a way in from outside.
- **One file, one place.** Two copies cannot be merged, so the computer would use the hosted one too.
- **Every call takes the file's one write lock.** That suits one person, not many at once.

## Tests

With no model and no network (the MCP tests are skipped without the `mcp` extra):

```sh
python -m unittest discover -s tests -t .
python -m tests.speed          # timings from 10 to 100,000 entries, about two minutes
```

`tests/test_two_clients.py` is the worked example of two assistants and one correction.
`tests/test_random.py` compares 300 random histories with a separate, slower version of the rules.
