"""The log and the rules.

Entries and links are only ever added. Whether an entry is current, replaced or on
hold is never stored: it is worked out from the links each time someone looks.
"""
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone

SCHEMA = """
create table if not exists entry(
  id integer primary key,              -- order in the log; never shown to anyone
  number integer not null unique,      -- random, so gaps say nothing about hidden entries
  recorded text not null, dated text not null, author text not null, job text,
  body text not null, erased text);
create table if not exists limits(     -- a reader needs every label that has not been released
  entry integer not null, label text not null, released text,
  primary key(entry, label)) without rowid;
create table if not exists link(       -- the child is always the newer entry
  child integer not null, parent integer not null,
  kind text not null check(kind in ('rests_on', 'replaces', 'withdraws')),
  primary key(child, parent, kind), check(child > parent)) without rowid;
create index if not exists link_parent on link(parent, kind);
create index if not exists entry_job on entry(author, job);
create table if not exists draft(entry integer primary key);  -- work to hand over, not a fact
create table if not exists aside(      -- what the writer of an entry had read but did not list
  entry integer not null, other integer not null,       -- as used, and changes it may not have read
  kind text not null check(kind in ('unlisted', 'unread')),
  primary key(entry, other, kind)) without rowid;
create table if not exists beside(     -- facts saved after this entry, by the same reply. Its writer
  child integer not null, parent integer not null,      -- knew them, so their changes count too
  primary key(child, parent)) without rowid;
create index if not exists beside_parent on beside(parent);
create table if not exists asks(       -- a change to an owner's entry that waits for the owner's yes
  entry integer not null, target integer not null, primary key(entry, target)) without rowid;
create index if not exists asks_target on asks(target);
create table if not exists access(who text primary key, labels text not null);
create table if not exists opened(who text, job text, entry integer,
  primary key(who, job, entry)) without rowid;
create table if not exists carried(who text, job text, label text,
  primary key(who, job, label)) without rowid;
create virtual table if not exists words using fts5(
  body, content='entry', content_rowid='id', tokenize='porter unicode61');

create trigger if not exists entry_fixed before update on entry
  when not (old.erased is null and new.erased is not null and new.body = ''
    and new.id = old.id and new.number = old.number and new.recorded = old.recorded
    and new.dated = old.dated and new.author = old.author and new.job is old.job)
  begin select raise(abort, 'entries are never edited'); end;
create trigger if not exists entry_kept before delete on entry
  begin select raise(abort, 'entries are never deleted'); end;
create trigger if not exists link_fixed before update on link
  begin select raise(abort, 'links are never edited'); end;
create trigger if not exists link_kept before delete on link
  begin select raise(abort, 'links are never deleted'); end;
create trigger if not exists draft_fixed before update on draft
  begin select raise(abort, 'drafts are never edited'); end;
create trigger if not exists draft_kept before delete on draft
  begin select raise(abort, 'drafts are never deleted'); end;
create trigger if not exists aside_fixed before update on aside
  begin select raise(abort, 'links are never edited'); end;
create trigger if not exists aside_kept before delete on aside
  begin select raise(abort, 'links are never deleted'); end;
create trigger if not exists asks_fixed before update on asks
  begin select raise(abort, 'questions are never edited'); end;
create trigger if not exists asks_kept before delete on asks
  begin select raise(abort, 'questions are never deleted'); end;
create trigger if not exists beside_fixed before update on beside
  begin select raise(abort, 'links are never edited'); end;
create trigger if not exists beside_kept before delete on beside
  begin select raise(abort, 'links are never deleted'); end;
"""

TABLES = {"entry", "limits", "link", "access", "opened", "carried", "words"}   # in every version
OWNER = "owner"
MAX_TEXT = 50_000
MAX_HELD = 10
NAME = re.compile(r"[\w.-]{1,64}")
STOP = frozenset(
    "a an the is are was were be been do does did has have had of in on at to for from by with "
    "and or what when where who which how why would could can will it its this that as about".split())

# :may is the reader's labels as JSON, or null for the owner.
SEES = """(:may is null or not exists(select 1 from limits l where l.entry = e.id
  and l.released is null and l.label not in (select value from json_each(:may))))"""
# Withdrawn entries and the notices that withdraw them stay out of searches.
LISTED = """e.erased is null
  and not exists(select 1 from link w where w.parent = e.id and w.kind = 'withdraws')
  and not exists(select 1 from link w where w.child = e.id and w.kind = 'withdraws')"""


class NotFound(LookupError):
    """No such entry, or one this reader may not see. The two are deliberately the same."""


class NotAllowed(PermissionError):
    """The rules do not let this caller do that."""


class Undecided(Exception):
    """Erasing has to wait: the owner has not said what happens to these entries."""

    def __init__(self, entries):
        self.entries = entries
        super().__init__("Nothing was erased. Decide on each of these first: "
                         + ", ".join(f"#{e.number}" for e in entries))


@dataclass(frozen=True)
class Entry:
    number: int
    dated: str
    author: str
    state: str            # current, unconfirmed, replaced, on hold, withdrawn, withdrawal or erased
    why: str              # what changed, naming only entries this reader may see
    text: str
    labels: tuple = ()    # these three are filled in for the owner only
    rests_on: tuple = ()
    replaces: tuple = ()


@dataclass(frozen=True)
class Question:
    """A change to the owner's own entries that an assistant asks the owner to confirm."""
    number: int
    text: str             # what would stand if the owner says yes
    was: tuple            # the owner's entries it would replace
    author: str
    job: str


@dataclass(frozen=True)
class Held:
    """Entries on hold because of a change, as far as whoever made it may see."""
    entries: tuple = ()   # cards for the newest few
    total: int = 0


@dataclass(frozen=True)
class Added:
    number: int
    new: bool             # False when this job had already saved exactly this
    state: str            # on hold already if a source changed while the work was under way
    why: str
    held: Held
    closest: tuple        # nearest current entries, in case this one replaces one of them


class _Undo(Exception):
    """Raised to leave a step without saving it."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f"not a usable name: {value!r}")
    return value


def _statements(script):
    whole = ""
    for line in script.splitlines(keepends=True):
        whole += line
        if sqlite3.complete_statement(whole):
            yield whole
            whole = ""


def _plain(text):
    if not isinstance(text, str):
        raise ValueError("The text has to be plain text.")
    return text


def _search_words(text):
    words = list(dict.fromkeys(_words(text)))
    return ([w for w in words if w not in STOP] or words)[:32]


def _card(text):
    """The start of an entry. Never all of it, so relying on one means opening it."""
    text = " ".join(text.split())
    return text[:min(160, len(text) // 2)] + "…"


class Memory:
    """One log in one SQLite file. Several processes may use the same file."""

    def __init__(self, path, create=False):
        if sqlite3.sqlite_version_info < (3, 42):     # older ones cannot wipe erased words
            raise sqlite3.NotSupportedError("Agent Memory needs SQLite 3.42 or later, and this"
                                            f" Python has {sqlite3.sqlite_version}.")
        path = str(path)
        existed = os.path.exists(path)
        if path != ":memory:" and not existed:
            if not create:
                raise FileNotFoundError(path)
            if not os.path.isdir(folder := os.path.dirname(path) or "."):
                raise ValueError(f"There is no folder {folder}.")
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self._lock, self._depth, self._memo = threading.RLock(), 0, {}
        self._releasing = False
        self.db = sqlite3.connect(path, isolation_level=None, timeout=30, check_same_thread=False)
        try:
            tables = {r[0] for r in self.db.execute("select name from sqlite_master")}
        except sqlite3.OperationalError:
            raise
        except sqlite3.DatabaseError:       # not a database at all
            tables = {"something else"}
        if tables and not TABLES <= tables:
            self.db.close()
            raise ValueError(f"{path} belongs to another program.")
        # secure_delete makes erasing overwrite the words on disk. recursive_triggers
        # stops "insert or replace" from slipping past the triggers above.
        for pragma in ("secure_delete=on", "recursive_triggers=on"):
            self.db.execute(f"pragma {pragma}").fetchall()
        self._share()
        with self._tx():        # all of it or none, so that no one meets half a memory
            for statement in _statements(SCHEMA):
                self.db.execute(statement)
            if not self.db.execute("select 1 from words_config where k = 'secure-delete'").fetchone():
                self.db.execute("insert into words(words, rank) values('secure-delete', 1)")

    def _share(self):
        """Let others read while one writes. SQLite does not wait its turn for this switch."""
        for wait in (0.05, 0.1, 0.2, 0.5, 1, 2, 5, None):
            try:
                return self.db.execute("pragma journal_mode=wal").fetchall()
            except sqlite3.OperationalError:
                if wait is None:
                    raise
                time.sleep(wait)

    def close(self):
        self.db.close()

    def owner(self):
        """Everything the owner can do. Never hand this to an assistant."""
        return Owner(self, OWNER, None, ())

    def session(self, who, job=None, labels=(), in_order=True, asks=False):
        """One assistant doing one job. `labels` limit everything it writes in this job.

        Links and limits are gathered per job, so use a new job for each conversation. Only
        this object knows what its writer has read, so keep it for the whole conversation. Pass
        in_order=False if calls may overlap, so that nothing shows what a text was written after.
        With asks=True, replacing an entry of the owner's is not refused but becomes a question,
        for a program that puts Owner.questions() in front of the owner.
        """
        if _name(who).casefold() == OWNER:
            raise NotAllowed("an assistant cannot be the owner")
        session = Session(self, who, _name(job or secrets.token_hex(8)),
                          tuple(sorted(map(_name, labels))), in_order, asks)
        with self._tx():
            if not set(session.labels) <= self._may(who):
                raise NotAllowed("an assistant cannot write under a label it does not have")
            # Kept with the job, so that continuing it later cannot lose the limit.
            self.db.executemany("insert or ignore into carried values(?, ?, ?)",
                                [(who, session.job, label) for label in session.labels])
        return session

    # Everything below runs inside one transaction that holds the write lock, so what
    # a caller is told and what is recorded always agree, across processes too.

    @contextmanager
    def _tx(self):
        with self._lock:
            if self._releasing:     # the same thread, such as another task on one event loop
                raise NotAllowed("Something is being released. Finish that first.")
            step = self._depth
            self.db.execute(f"savepoint s{step}" if step else "begin immediate")
            self._depth += 1
            self._memo.clear()
            try:
                yield
                self.db.execute(f"release s{step}" if step else "commit")
            except BaseException:
                self.db.execute(f"rollback to s{step}" if step else "rollback")
                raise
            finally:
                self._depth -= 1
                self._memo.clear()

    def _ids(self, sql, *args):
        named = len(args) == 1 and isinstance(args[0], dict)
        return [r[0] for r in self.db.execute(sql, args[0] if named else args)]

    def _may(self, who):
        """The labels this caller has now, or None for the owner, who sees everything."""
        if who == OWNER:
            return None
        row = self.db.execute("select labels from access where who = ?", (who,)).fetchone()
        if not row:
            raise NotAllowed(f"{who} has no access to this memory")
        return set(json.loads(row[0]))

    def _reader(self, who):
        may = self._may(who)
        return {"may": None if may is None else json.dumps(sorted(may))}

    def _sees(self, who, i):
        sql = f"select 1 from entry e where e.id = :i and {SEES}"
        if who != OWNER:
            sql += (" and e.erased is null and not exists"
                    "(select 1 from link w where w.parent = e.id and w.kind = 'withdraws')")
        return bool(self.db.execute(sql, {"i": i, **self._reader(who)}).fetchone())

    def _find_id(self, who, number):
        try:
            ids = self._ids("select id from entry where number = ?", number)
        except OverflowError:       # larger than any number the database can hold
            ids = []
        if not ids or not self._sees(who, ids[0]):
            raise NotFound(f"There is no entry #{number}.")
        return ids[0]

    def _labels(self, i):
        return set(self._ids("select label from limits where entry = ? and released is null", i))

    # Working out the state of an entry.

    def _links(self, i, kind, up):
        key = (i, kind, up)
        if key not in self._memo:
            here, there = ("child", "parent") if up else ("parent", "child")
            self._memo[key] = self._ids(
                f"select {there} from beside where {here} = ?", i) if kind == "beside" else self._ids(
                f"select {there} from link where {here} = ? and kind = ?", i, kind)
        return self._memo[key]

    def _under(self, starts):
        """These and everything their writers relied on, but not the changes they may not have read.
        What one reply saved can lead back to itself."""
        return self._walk(starts, lambda i: {*self._links(i, "rests_on", up=True), *self._beside(i)})

    def _above(self, starts):
        """These and everything that relies on them."""
        return self._walk(starts, lambda i: {*self._links(i, "rests_on", up=False),
                                             *self._links(i, "beside", up=False)})

    def _walk(self, starts, step):
        seen, todo = set(starts), list(starts)
        while todo:
            new = step(todo.pop()) - seen
            seen |= new
            todo += new
        return seen

    def _beside(self, i):
        """What else its reply knew: later facts, but not the changes made by the reply itself."""
        beside = set(self._links(i, "beside", up=True))
        return beside.difference(self._aside(i, "unread")) if beside else beside

    def _reach(self, starts, kind, up, done=None):
        """Everything linked to these. Goes no further where `done` is already worked out."""
        seen, todo = set(starts), list(starts)
        while todo:
            for i in self._links(todo.pop(), kind, up):
                if i not in seen and (done, i) not in self._memo:
                    seen.add(i)
                    todo.append(i)
        return seen

    def _replaced_by(self, i, apart_from=None):
        """The newest entries that stand in for this one now. Empty if it still stands."""
        first = [c for c in self._links(i, "replaces", up=False) if c != apart_from]
        for c in sorted(self._reach(first, "replaces", up=False, done="ends"), reverse=True):
            if ("ends", c) not in self._memo:
                ends = set().union(*(self._memo["ends", n]
                                     for n in self._links(c, "replaces", up=False)))
                # A withdrawn replacement does not count, but one that came after it does.
                if not ends and not self._links(c, "withdraws", up=False):
                    ends = {c}
                self._memo["ends", c] = ends
        return set().union(*(self._memo["ends", c] for c in first))

    def _redone(self, i):
        """Whether this is a draft that only newer drafts, no more limited, took the place of."""
        if ("redone", i) not in self._memo:
            # A replacement that was taken back no longer counts, unless another came after it.
            stand = [n for n in self._reach([i], "replaces", up=False) if n == i
                     or not self._links(n, "withdraws", up=False) or self._replaced_by(n)]
            self._memo["redone", i] = all(self._is_draft(n) and self._labels(n) <= self._labels(i)
                                          for n in stand)
        return self._memo["redone", i]

    def _is_draft(self, i):
        return bool(self._ids("select 1 from draft where entry = ?", i))

    def _aside(self, i, kind):
        return self._ids("select other from aside where entry = ? and kind = ?", i, kind)

    def _drafts_before(self, ids):
        """These, and the drafts they were done again from: work resting on those may stand still."""
        seen, todo = set(ids), [i for i in ids if self._is_draft(i)]
        while todo:
            for i in self._links(todo.pop(), "replaces", up=True):
                if i not in seen and self._is_draft(i):
                    seen.add(i)
                    todo.append(i)
        return seen

    def _unseen_changes(self, i):
        """Changes to anything this entry rests on that its writer had not seen.

        Returns {(the change, the source it changed)}. Opening the change and writing
        again is what clears a hold, so a hold cannot be passed on by copying, and
        somebody else having read the change does not clear it.
        A draft done again is not a change: what the draft itself rested on still counts.
        """
        memo = self._memo
        if ("changes", i) not in memo:
            under = lambda n: {*self._links(n, "rests_on", up=True), *self._links(n, "beside", up=True)}
            todo = sorted(self._walk([i], lambda n: {s for s in under(n) if ("changes", s) not in memo}))
            memo.update({("changes", n): set() for n in todo})
            # Sources come first. But what one reply saved can lead back to itself: then go round
            # until nothing is added.
            again = True
            while again:
                again = False
                for n in todo:
                    known = {*self._links(n, "rests_on", up=True), *self._beside(n)}
                    found = self._changes_to(under(n), n, known)
                    again |= found != memo["changes", n] and bool(self._links(n, "beside", up=False))
                    memo["changes", n] = found
        return memo["changes", i]

    def _known(self, n):
        """What its writer is on record as having known, used or not."""
        return {*self._links(n, "rests_on", up=True), *self._beside(n), *self._aside(n, "unlisted")}

    def _changes_to(self, sources, n, known=None):
        """The unseen changes if entry n rested on these. Its writer had read them, or only `known`."""
        found = set()
        for s in sources:
            rewritten = n in self._links(s, "replaces", up=False)
            ends = set() if self._redone(s) else self._replaced_by(s, apart_from=n)
            found |= {(c, s) for c in (*self._links(s, "withdraws", up=False), *ends)}
            # A rewrite, or a source merely taken back, still rests on what was under it.
            if rewritten or not ends:
                found |= self._unseen_changes(s)
        # Taking the place of a change does not show that its writer had read it.
        for old in set(self._links(n, "replaces", up=True)).difference(sources):
            found |= {(old, s) for s in self._reach([old], "replaces", up=True) if s in sources}
        known = sources if known is None else known
        return {(c, s) for c, s in found if c != n and c not in known}

    def _news(self, entries, sources, n=None):
        """Which of these change something entry n would rest on, even if they were changed since."""
        found = {c for c, _ in self._changes_to(sources, n)}
        older = lambda i: self._reach([i, *self._links(i, "withdraws", up=True)], "replaces", up=True)
        return {i for i in entries if i in found or i not in sources and older(i) & sources}

    def _state(self, who, i):
        number = lambda n: self._ids("select number from entry where id = ?", n)[0]
        shown = lambda ids: ", ".join(f"#{number(n)}" for n in sorted(ids) if self._sees(who, n))
        if self._ids("select 1 from entry where id = ? and erased is not null", i):
            return "erased", ""
        if notices := self._links(i, "withdraws", up=False):
            return "withdrawn", shown(notices)
        if targets := self._links(i, "withdraws", up=True):
            return "withdrawal", f"takes back #{number(targets[0])}"
        if ends := self._replaced_by(i):
            return "replaced", "by " + (shown(ends) or "an entry you may not see")
        if changes := self._unseen_changes(i):
            for change, source in sorted(changes, reverse=True):
                if self._sees(who, change):
                    verb = "withdrawn" if self._links(change, "withdraws", up=True) else "replaced"
                    name = f"#{number(source)}" if self._sees(who, source) else "a source"
                    return "on hold", f"{name} was {verb}, see #{number(change)}"
            return "on hold", "a source changed in a way you may not see; ask the owner"
        if targets := self._ids("select target from asks where entry = ?", i):
            return "unconfirmed", f"would replace {shown(targets)} if the owner says yes"
        if waiting := [n for n in self._ids("select entry from asks where target = ?", i)
                       if self._sees(who, n) and self._state(who, n)[0] == "unconfirmed"]:
            return "current", f"but the owner is asked whether {shown(waiting)} replaces it"
        return "current", ""

    def _entry(self, who, i, card=False):
        number, dated, author, body = self.db.execute(
            "select number, dated, author, body from entry where id = ?", (i,)).fetchone()
        state, why = self._state(who, i)
        extra = {}
        if who == OWNER and not card:
            numbers = "select number from entry join link on parent = id where child = ? and kind = ?"
            extra = dict(labels=tuple(sorted(self._labels(i))),
                         rests_on=tuple(self._ids(numbers, i, "rests_on")),
                         replaces=tuple(self._ids(numbers, i, "replaces")))
        return Entry(number, dated, author, state, why, _card(body) if card else body, **extra)

    def _held(self, who, among):
        return [i for i in sorted(among)
                if self._sees(who, i) and self._state(who, i)[0] == "on hold"]

    def _search(self, who, text, count):
        words = _search_words(text)
        if not words:
            return []
        rows = self.db.execute(
            f"""select e.id from words cross join entry e on e.id = words.rowid
                where words match :q and {SEES} and {LISTED} order by words.rank limit :n""",
            {"q": " OR ".join(f'"{w}"' for w in words), "n": count, **self._reader(who)})
        return [r[0] for r in rows]


class Session:
    """The four commands, for one caller and one job."""

    def __init__(self, memory, who, job, labels, in_order=True, asks=False):
        self.memory, self.who, self.job, self.labels = memory, who, job, labels
        self._in_order, self._asks = in_order, asks
        self._read = set()                  # what its writer has read
        self._reply = self._before = None   # what this reply opened; what its job knew before it
        self._saved = {}                    # what this reply saved, and whether it gave a list
        self._asked = set()                 # the questions this reply raised

    @contextmanager
    def reply(self):
        """For the program running the assistant: carry out the calls of one reply in here. They
        were all written before any was answered, so what one opens, the others had not read, and
        what one changes, the others may not have taken in, whichever is carried out first.

        It is saved as a whole when the block ends, so nobody meets half a correction. Raise in
        it to save none of it. Other programs wait meanwhile, so don't ask a model or a person."""
        m = self.memory
        with m._lock:
            if m._depth:
                raise NotAllowed("Another reply is being carried out. Finish that first.")
        read = set(self._read)      # what is undone was never read
        try:
            with m._tx():
                self._reply, self._before = set(), set(self._opened()) | self._own()
                yield
            read = self._read | self._reply
        finally:
            self._read = read
            self._reply = self._before = None
            self._saved, self._asked = {}, set()

    def _show(self, ids):
        """Cards. Their words count towards the limits on what this job writes next."""
        if self.who != OWNER:
            for i in ids:
                self.memory.db.executemany("insert or ignore into carried values(?, ?, ?)", [
                    (self.who, self.job, label) for label in self.memory._labels(i)])
        return [self.memory._entry(self.who, i, card=True) for i in ids]

    def _mention(self, ids):
        """Cards nobody asked for. They leave out words that would add to the job's limits."""
        cards, limits = [self.memory._entry(self.who, i, card=True) for i in ids], self._limits()
        return [card if self.who == OWNER or self.memory._labels(i) <= limits
                else replace(card, text="(limited: open it to read it)")
                for i, card in zip(ids, cards)]

    def _limits(self):
        """The labels on whatever this job writes now."""
        return set(self.memory._ids("select label from carried where who = ? and job = ?",
                                    self.who, self.job))

    def _now_held(self, ids):
        held = self.memory._held(self.who, ids)
        return Held(tuple(self._mention(held[::-1][:MAX_HELD])), len(held))

    def find(self, text, count=10):
        with self.memory._tx():
            return self._show(self.memory._search(self.who, text, count))

    def open(self, number):
        """The full entry, then cards for up to two entries either side of it."""
        m = self.memory
        with m._tx():
            i = m._find_id(self.who, number)
            self._show([i])
            if self.who != OWNER:
                m.db.execute("insert or ignore into opened values(?, ?, ?)", (self.who, self.job, i))
            near = []
            for side, order in (("<", "desc"), (">", "asc")):
                near += [r[0] for r in m.db.execute(
                    f"""select e.id from entry e where e.id {side} :i and {SEES} and {LISTED}
                        order by e.id {order} limit 2""", {"i": i, **m._reader(self.who)})]
            found = m._entry(self.who, i), self._mention(sorted(near))
        (self._read if self._reply is None else self._reply).add(i)
        return found

    def add(self, text, replaces=(), dated=None, draft=False, uses=None):
        """Save an entry. It rests on what it replaces and on everything this job opened or
        saved, and keeps their limits. If the writer lists what the text is based on, `uses`
        stands in for that everything. A change its writer had not read puts it on hold. The same
        words again are the same save, unless they replace the first: that is a second look.

        For the program running the assistant: `draft` marks work to hand over. What else the job
        saves does not rest on it, and doing it again puts no other work on hold."""
        if self._asks and not draft:
            with self.memory._tx():
                if asked := self._ask(text, replaces, dated, uses):
                    return asked
                return self._add(text, replaces, dated, None, draft, uses)
        return self._add(text, replaces, dated, None, draft, uses)

    def _ask(self, text, replaces, dated, uses):
        """If this would replace something of the owner's: save it as a question instead. The
        owner's entry stands until the owner says yes. Rewording a question asks it anew."""
        m, targets, own = self.memory, {}, []
        for number in replaces:
            i = m._find_id(self.who, number)
            e = m._entry(self.who, i, card=True)
            if e.author == OWNER:
                if e.state in ("withdrawal", "replaced"):
                    raise NotAllowed(f"#{number} is {e.state} {e.why}. Replace what stands now instead.")
                targets[number] = i
            else:
                own.append(number)
                if e.state == "unconfirmed":
                    targets |= {m._entry(self.who, t, card=True).number: t for t in
                                m._ids("select target from asks where entry = ?", i)}
        if not targets:
            return None
        # As limited as what it would replace, as any replacement is, also if this job never opened that.
        labels = self._writable(self._limits().union(
            *map(m._labels, [*targets.values(), *(m._find_id(self.who, n) for n in own)])))
        added = self._add(text, own, dated, labels, uses=[*targets, *(uses or ())])
        i = m._find_id(self.who, added.number)
        m.db.executemany("insert or ignore into asks values(?, ?)", [(i, t) for t in targets.values()])
        # What the same reply saved was written before the owner could answer, as with any change.
        m.db.executemany("insert or ignore into aside values(?, ?, 'unread')",
                         [(n, i) for n in self._saved if n != i])
        if self._reply is not None:
            self._asked.add(i)
        m._memo.clear()
        e = m._entry(self.who, i, card=True)
        return replace(added, state=e.state, why=e.why, closest=())

    def _add(self, text, replaces, dated, labels, draft=False, uses=None):
        m, text = self.memory, _plain(text)
        with m._tx():
            olds = [m._find_id(self.who, n) for n in dict.fromkeys(replaces)]
            for i in olds:
                e = m._entry(self.who, i, card=True)
                if e.author == OWNER != self.who:
                    raise NotAllowed(f"Only the owner can replace #{e.number}."
                                     " Tell them what changed and ask them to.")
                if e.state in ("withdrawal", "withdrawn", "erased"):
                    raise NotAllowed(f"#{e.number} cannot be replaced. Its state is: {e.state}.")
            copy = self._copy(text)
            for old in olds:
                ends = m._replaced_by(old, apart_from=copy)
                if ends and all(m._sees(self.who, n) for n in ends):
                    e = m._entry(self.who, old, card=True)
                    raise NotAllowed(f"#{e.number} is already replaced {e.why}. Replace that instead.")
            if labels is None:
                labels = self._writable(self._limits().union(*map(m._labels, olds)))
            again = copy is not None and set(olds) <= set(m._links(copy, "replaces", up=True))
            if uses is not None:
                uses = {m._find_id(self.who, n) for n in uses}
            sources, unlisted, unread, own = self._sources(olds, uses, copy if again else None)
            new = (not again or bool(m._links(copy, "withdraws", up=False))
                   or not self._covers(copy, sources, olds, labels, draft))
            i = self._put(text, dated) if new else copy
            asked = bool(olds)
            if new:
                # What is saved never changes, not even its links or limits: others may have
                # read it already. So saying more about a copy means taking its place.
                if copy is not None:
                    if m._state(self.who, copy)[0] in ("current", "on hold"):
                        olds = list({*olds, copy})
                    sources = sources | {copy}
                    labels = labels | m._labels(copy)
                m.db.executemany("insert into limits(entry, label) values(?, ?)",
                                 [(i, label) for label in labels])
                m.db.executemany("insert into link values(?, ?, 'rests_on')",
                                 [(i, s) for s in sources])
                m.db.executemany("insert into link values(?, ?, 'replaces')",
                                 [(i, old) for old in olds])
                m.db.executemany("insert into aside values(?, ?, ?)",
                                 [(i, c, "unread") for c in unread])
                if draft:
                    m.db.execute("insert into draft values(?)", (i,))
                if self.who != OWNER:       # what the job writes next may repeat this
                    m.db.executemany("insert or ignore into carried values(?, ?, ?)",
                                     [(self.who, self.job, label) for label in labels])
            m.db.executemany("insert or ignore into aside values(?, ?, 'unlisted')",
                             [(i, s) for s in unlisted - {i}])
            m.db.executemany("insert or ignore into aside values(?, ?, 'unread')", [(i, c) for c in own])
            m.db.executemany("insert or ignore into aside values(?, ?, 'unread')",
                             [(i, c) for c in self._asked - {i}])
            if uses is None:
                m.db.executemany("insert or ignore into beside values(?, ?)", [(i, c) for c in own])
            m._memo.clear()
            linked = set() if draft else self._link_earlier(i)
            before = m._drafts_before(olds)
            held = self._now_held(m._above(before | linked) - {i, *before})
            closest = []
            if new and not asked:
                near = [n for n in m._search(self.who, text, 16)
                        if n != i and not m._replaced_by(n)]
                closest = self._mention(near[:5])
            e = m._entry(self.who, i, card=True)
            saved = Added(e.number, new, e.state, e.why, held, tuple(closest))
        self._read.add(i)
        if self._reply is not None:
            self._saved[i] = uses is not None and self._saved.get(i, True)
        return saved

    def _changed_by(self, i):
        """The facts that an entry replaced or took back. Whoever wrote it knew them."""
        m = self.memory
        return {old for kind in ("replaces", "withdraws") for old in m._links(i, kind, up=True)
                if not m._is_draft(old)}

    def _link_earlier(self, i):
        """The writer of a reply knew this fact, and what it changes, when it wrote what the reply
        saved before it. So they count there as they do where they came first: a change to them
        holds what gave no list, and warns about the rest. Returns what it can hold."""
        m, linked = self.memory, set()
        for n, listed in self._saved.items():
            for fact in (*sorted(self._changed_by(i) - {n}), i):
                known = m._known(n)
                if fact == n or fact in known:
                    continue
                if m._news({fact}, known, n):     # it must go on counting as a change
                    m.db.execute("insert or ignore into aside values(?, ?, 'unread')", (n, fact))
                elif listed:
                    m.db.execute("insert into aside values(?, ?, 'unlisted')", (n, fact))
                if not listed:
                    m.db.execute("insert or ignore into beside values(?, ?)", (n, fact))
                    linked.add(n)
                m._memo.clear()
        return linked

    def _sources(self, olds, uses, copy):
        """What an entry saved now rests on, what its writer had read but did not list, and the
        changes among them that it may not have read when it wrote this, then those of its own reply.
        In place of such a change stands what it changed, so the change puts the entry on hold."""
        m = self.memory
        if self.who == OWNER:
            return set(), set(), set(), set()
        opened = set(self._opened())
        known = (opened if self._before is None else self._before) | self._own()
        saved = set() if self._before is None else known - self._before
        # Not for a correction that puts something else in the place of a version it took back.
        changed = {i for i in set().union(*map(self._changed_by, saved))
                   if not m._reach([i], "replaces", up=True) & set(olds) - {i}}
        known |= changed
        if copy is not None:    # what has changed since under anything its writer relied on or knew
            newer = m._reach(m._walk([copy], m._known), "replaces", up=False)
            newer |= {n for i in newer for n in m._links(i, "withdraws", up=False)}
            # To have read a change since is no reason for the same words to rest on it.
            known -= {i for i in newer - m._known(copy) - saved - changed
                      if m._links(i, "replaces", up=True) or m._links(i, "withdraws", up=True)}
        listed = {*olds, *(known if uses is None else uses)}
        if self._in_order:
            read = self._read
        else:       # the job made these changes and has looked at them since
            read = opened & set(m._ids("select id from entry where author = ? and job = ?",
                                       self.who, self.job))
        if saved:
            read = read | (changed - m._news(changed, self._before))
            read -= m._news(saved, (self._before | changed | listed) - saved)
        if copy is None:
            # Numbers are random, so naming one shows that this was written after it was given
            # out, and so after everything the job had opened by then.
            named = [i for i in olds if m._ids("select 1 from entry where id = ? and author = ?"
                                               " and job = ?", i, self.who, self.job)]
            read = read.union(named, *(m._aside(i, "unread") for i in named))
        else:       # the same save again does not show that it takes in what changed under it
            read = read - newer | m._known(copy).difference(m._aside(copy, "unread"))
        # Replacing something seen only as a card is fine if nothing older was used.
        read |= {i for i in olds if i not in opened
                 and not listed & (m._reach([i], "replaces", up=True) - {i})}
        unread = set()

        def settle(todo):
            settled, todo = set(), set(todo)
            while todo:
                i = todo.pop()
                before = {*m._links(i, "replaces", up=True), *m._links(i, "withdraws", up=True)}
                if i in read or not before:
                    settled.add(i)
                else:
                    unread.add(i)
                    todo |= before
            return settled

        sources = settle(listed)
        unlisted = settle(known) - sources
        if copy is not None:    # nor what changed beside it
            unlisted -= m._news(unlisted, m._known(copy), copy)
        return sources, unlisted, unread, unread & (saved | changed)

    def _own(self):
        """What this job knows without opening it: the facts it saved and the changes it made."""
        return set(self.memory._ids(
            """select id from entry e where author = :who and job = :job
                 and not exists(select 1 from draft where entry = e.id)""",
            {"who": self.who, "job": self.job}))

    def _opened(self):
        return self.memory._ids("select entry from opened where who = ? and job = ?",
                                self.who, self.job)

    def _copy(self, text):
        """The entry in which this job last saved the same words, whatever became of it."""
        if self.who == OWNER:
            return None
        ids = self.memory._ids("select id from entry where author = ? and job = ? and body = ?"
                               " and erased is null order by id desc limit 1",
                               self.who, self.job, text)
        self._writable(set().union(*map(self.memory._labels, ids)))
        return ids[0] if ids else None

    def _covers(self, i, sources, olds, labels, draft):
        """Whether an entry already has all of these, as when a save is simply repeated."""
        links = self.memory._links
        had = self.memory._ids("select label from limits where entry = ?", i)  # widened or not
        return (self.memory._is_draft(i) == draft and sources <= {
                    i, *links(i, "rests_on", up=True), *links(i, "beside", up=True)}
                and set(olds) <= {i, *links(i, "replaces", up=True)} and labels <= set(had))

    def _writable(self, labels):
        """Check that this job may still save, under these labels."""
        may = self.memory._may(self.who)
        if self.who != OWNER and self.memory._ids(
                """select 1 from entry where author = :who and job = :job and erased is not null
                   union all select 1 from opened o join entry e on e.id = o.entry
                   where o.who = :who and o.job = :job and e.erased is not null limit 1""",
                {"who": self.who, "job": self.job}):
            raise NotAllowed("This job knows something that has since been erased, "
                             "so nothing more can be saved from it. Start a new conversation.")
        if may is not None and not labels <= may:
            raise NotAllowed("This job has read something you may no longer see, "
                             "so nothing more can be saved from it. Start a new conversation.")
        return labels

    def _put(self, text, dated):
        m = self.memory
        if not text.strip() or "\0" in text:
            raise ValueError("There is no text to save.")
        if len(text) > MAX_TEXT:
            raise ValueError(f"Too long: {len(text)} characters, and the limit is {MAX_TEXT}. Split it.")
        dated = datetime.fromisoformat(dated).isoformat() if dated else _now()
        while m._ids("select 1 from entry where number = ?",
                     number := 1_000_000 + secrets.randbelow(9_000_000)):
            pass
        i = m.db.execute(
            "insert into entry(number, recorded, dated, author, job, body) values(?, ?, ?, ?, ?, ?)",
            (number, _now(), dated, self.who, self.job, text)).lastrowid
        m.db.execute("insert into words(rowid, body) values(?, ?)", (i, text))
        return i

    def withdraw(self, number, reason=""):
        """Take back an entry. Returns what is now Held."""
        m, reason = self.memory, _plain(reason)
        with m._tx():
            i = m._find_id(self.who, number)
            e = m._entry(self.who, i)
            if self.who not in (OWNER, e.author):
                raise NotAllowed(f"Only {e.author} or the owner can withdraw #{number}.")
            if e.state in ("withdrawal", "withdrawn", "erased"):
                raise NotAllowed(f"#{number} cannot be withdrawn. To bring something back, add it again.")
            labels = self._writable(self._limits() | m._labels(i))
            notice = self._put(reason if reason.strip() else "No reason given.", None)
            m.db.executemany("insert into limits(entry, label) values(?, ?)",
                             [(notice, label) for label in labels])
            m.db.execute("insert into link values(?, ?, 'withdraws')", (notice, i))
            m._memo.clear()
            linked = self._link_earlier(notice)
            held = self._now_held(m._above({i, *linked}) - {i})
        self._read.add(notice)
        return held

    def _changed(self, changes):
        """(what it was, the change) for each, in full."""
        m = self.memory
        return [(m._entry(self.who, source), m._entry(self.who, change))
                for change, source in sorted(changes)
                if m._sees(self.who, source) and m._sees(self.who, change)]

    def why_held(self, number):
        """(what it was, the change) for each change that puts an entry on hold."""
        with self.memory._tx():
            return self._changed(self.memory._unseen_changes(self.memory._find_id(self.who, number)))

    def unlisted_changes(self, number):
        """The same for what its writer, or the writer of anything under it, had read and did not
        list as used, or may not have read. These stop nothing."""
        m, changes = self.memory, set()
        with m._tx():
            i = m._find_id(self.who, number)
            for n in m._under([i]):
                changes |= m._changes_to(m._known(n), n)
                # It may have been written with a change in mind that was taken back since.
                changes |= {(notice, c) for c in m._aside(n, "unread")
                            for notice in m._links(c, "withdraws", up=False)}
            return self._changed({(c, s) for c, s in changes if c not in m._known(i)})

    @contextmanager
    def release(self, number, to=(), warn=None):
        """For the program running the assistant: check a piece of work as it goes out.

            with session.release(draft, to=["logistics"]) as text:
                publish(text)

        Refuses unless the entry is current and this caller, and everyone in `to`, may
        still see it. `warn(was, now)` is called first for each of `unlisted_changes`, and stops
        the release if it raises. Nothing in the log can change from then until the block ends,
        so keep it short: ask the owner before, and here only check that nothing is new.
        Until then, anything else that uses this Memory from the same thread is refused,
        other tasks on its event loop included; other threads and programs wait.
        """
        m = self.memory
        with m._tx():
            i = m._find_id(self.who, number)
            e = m._entry(self.who, i)
            if e.state != "current":
                raise NotAllowed(f"#{number} is {e.state}{': ' + e.why if e.why else ''}.")
            for other in to:
                if not m._sees(other, i):
                    raise NotAllowed(f"{other} may not see #{number}.")
            changes = self.unlisted_changes(number) if warn else ()
            m._releasing = True
            try:
                for was, now in changes:
                    warn(was, now)
                yield e.text
            finally:
                m._releasing = False


class Owner(Session):
    """The same four commands with no limits, and the things only the owner decides."""

    def add(self, text, replaces=(), dated=None, labels=None):
        """Without `labels`, a replacement keeps the limits of what it replaces.
        Give an empty list to let every assistant see it."""
        return self._add(text, replaces, dated,
                         None if labels is None else set(map(_name, labels)))

    def questions(self):
        """The changes to the owner's entries that wait for a yes or no, oldest first. One whose
        entry the owner has changed since is no longer asked."""
        m = self.memory
        with m._tx():
            asked = []
            for i in m._ids("select distinct entry from asks order by entry"):
                if m._state(OWNER, i)[0] == "unconfirmed":
                    number, text, who, job = m.db.execute(
                        "select number, body, author, job from entry where id = ?", (i,)).fetchone()
                    was = m._ids("select target from asks where entry = ? order by target", i)
                    asked.append(Question(number, text, tuple(m._entry(OWNER, t) for t in was), who, job))
            return asked

    def answer(self, number, yes, text=None):
        """Settle a question. Yes puts the new words, or the owner's own `text`, in the place of the
        old entry, as the owner's. No takes the question back. Work resting on whichever is wrong
        goes on hold. Returns the number of the owner's new entry, or None."""
        m = self.memory
        with m._tx():
            [q] = [q for q in self.questions() if q.number == number] or [None]
            if q is None:
                raise NotAllowed(f"#{number} is not a question that waits for an answer.")
            if not yes:
                self.withdraw(number, "The owner said no to this change.")
                return None
            text = q.text if text is None else text
            new = self.add(text, [*(w.number for w in q.was), number]).number
            if text == q.text:
                # Whoever had read the question had read these very words, so the answer is no news.
                i, g = m._find_id(OWNER, number), m._find_id(OWNER, new)
                fresh = "and not exists(select 1 from aside a where a.entry = {} and a.other = :i and a.kind = 'unread')"
                m.db.execute(f"""insert or ignore into beside
                    select child, :g from link where parent = :i and kind = 'rests_on' {fresh.format("child")}
                    union select child, :g from beside where parent = :i {fresh.format("child")}""",
                             {"g": g, "i": i})
                m.db.execute(f"""insert or ignore into aside select entry, :g, 'unlisted' from aside x
                    where other = :i and kind = 'unlisted' {fresh.format("x.entry")}""", {"g": g, "i": i})
                m._memo.clear()
            return new

    def hinges_on(self, number):
        """The open questions whose answer, one way or the other, would put this entry on hold.
        Found by trying both answers and undoing them."""
        m = self.memory

        def outcome():
            i = m._find_id(OWNER, number)
            return m._state(OWNER, i)[0]
        found = []
        with m._tx():
            now = outcome()
            for q in self.questions():
                for yes in (True, False):
                    try:
                        with m._tx():
                            self.answer(q.number, yes)
                            then = outcome()
                            raise _Undo
                    except _Undo:
                        pass
                    if then != now:
                        found.append(q)
                        break
        return found

    def allow(self, who, labels=()):
        """Set the labels an assistant has. This replaces the ones it had."""
        if _name(who).casefold() == OWNER:
            raise NotAllowed("the owner already sees everything")
        with self.memory._tx():
            self.memory.db.execute(
                "insert into access values(?, ?) on conflict(who) do update set labels = excluded.labels",
                (who, json.dumps(sorted(set(map(_name, labels))))))

    def remove(self, who):
        """Shut an assistant out completely. What it wrote stays."""
        with self.memory._tx():
            self.memory.db.execute("delete from access where who = ?", (who,))

    def widen(self, number, label):
        """Let readers see one entry without needing this label."""
        m = self.memory
        with m._tx():
            i = m._find_id(OWNER, number)
            if label not in m._labels(i):
                raise ValueError(f"#{number} is not limited to {label}.")
            m.db.execute("update limits set released = ? where entry = ? and label = ?",
                         (_now(), i, label))

    def held(self):
        """Everything on hold."""
        m = self.memory
        with m._tx():
            changed = m._ids("select distinct parent from link where kind <> 'rests_on'")
            return self._show(m._held(OWNER, m._above(changed)))

    def erase(self, number, also=(), keep=()):
        """Destroy the words of an entry, leaving its number, date and author.

        Words travel, so this first gathers everything that rests on the entry, replaced
        it or withdrew it, and anything else in the log that shares a run of five words
        (or all of it, if it is shorter). Looser rewording elsewhere is not detected.
        Until each is listed in `also` or `keep` it raises Undecided and erases nothing.
        Returns False if another program was reading, which can leave old words in the
        file next to the database (-wal) until that program closes. Copies and backups
        of the file are not touched.
        """
        m = self.memory
        if m._depth:
            raise NotAllowed("erasing cannot be part of another step")
        if both := set((number, *also)) & set(keep):
            raise ValueError("Nothing was erased. Listed both to erase and to keep: "
                             + ", ".join(f"#{n}" for n in sorted(both)))
        with m._tx():
            targets = {m._find_id(OWNER, n) for n in (number, *also)}
            decided = targets | {m._find_id(OWNER, n) for n in keep}
            bodies = dict(m.db.execute("select id, body from entry where erased is null"))
            touched, todo = set(targets), list(targets & bodies.keys())
            while todo:
                for i in m._ids("select child from link where parent = :i union select entry"
                                " from aside where other = :i union select child"
                                " from beside where parent = :i", {"i": todo.pop()}):
                    if i not in touched:
                        touched.add(i)
                        todo.append(i)
            for target in targets & bodies.keys():
                size = min(5, len(_words(bodies[target])))
                runs = _runs(bodies[target], size)
                touched |= {i for i, body in bodies.items() if runs & _runs(body, size)}
            touched &= bodies.keys()
            if touched - decided:
                raise Undecided([m._entry(OWNER, i) for i in sorted(touched - decided)])
            for i in targets & bodies.keys():
                m.db.execute("insert into words(words, rowid, body) values('delete', ?, ?)",
                             (i, bodies[i]))
                m.db.execute("insert into words(rowid, body) values(?, '')", (i,))
                m.db.execute("update entry set body = '', erased = ? where id = ?", (_now(), i))
        busy = m.db.execute("pragma wal_checkpoint(truncate)").fetchone()[0]
        return not busy


def _words(text):
    return re.findall(r"\w+", text.lower())


def _runs(text, size):
    words = _words(text)
    return {tuple(words[k:k + size]) for k in range(len(words) - size + 1)} if size else set()
