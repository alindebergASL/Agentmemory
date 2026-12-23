"""Random histories, checked against a slow, plain restatement of the rules."""
import random
import re
import unittest

from agent_memory import Memory, NotAllowed, NotFound, run

ACCESS = {"a": {"red", "blue"}, "b": {"red"}, "c": set()}


class Plain:
    """What the rules say, kept in ordinary Python and recalculated from nothing."""

    def __init__(self):
        self.order, self.author, self.labels = [], {}, {}
        self.sources, self.replaced, self.notice = {}, {}, {}
        self.job, self.drafts = {}, set()
        self.unread, self.unlisted, self.beside = {}, {}, {}
        self.settled = None         # what has changed under each, while that is worked out

    def put(self, n, who, labels, sources=(), job=None):
        self.order.append(n)
        self.author[n], self.labels[n], self.sources[n] = who, set(labels), set(sources)
        self.replaced[n], self.job[n] = [], job
        self.unread[n], self.unlisted[n], self.beside[n] = set(), set(), set()

    def sees(self, who, n):
        return self.labels[n] <= ACCESS[who] and n not in self.notice

    def ends(self, n, skip=None):
        found = set()
        for r in self.replaced[n]:
            if r != skip:
                found |= self.ends(r) or (set() if r in self.notice else {r})
        return found

    def redone(self, n):
        later, todo = set(), [n]
        while todo:
            later.update(new := self.replaced[todo.pop()])
            todo += new
        return n in self.drafts and all(r in self.drafts and self.labels[r] <= self.labels[n]
                                        for r in later if r not in self.notice or self.ends(r))

    def change(self, n):
        return n in self.notice.values() or any(n in new for new in self.replaced.values())

    def own(self, job):
        """What the job saved: its facts and changes. Not its drafts."""
        return {n for n in self.order if self.job[n] is job and n not in self.drafts}

    def olds(self, n):
        """What this took the place of, or took back."""
        return {old for old, new in self.replaced.items() if n in new} | {
            old for old, notice in self.notice.items() if notice == n}

    def before(self, n):
        olds = {old for old, new in self.replaced.items() if n in new}
        return olds.union(*map(self.before, olds))

    def stands(self, n, read):
        """What to rest on for this: itself if it was read, or else what it changed."""
        if n in read or not self.olds(n):
            return {n}
        return set().union(*(self.stands(old, read) for old in self.olds(n)))

    def missed(self, n, read):
        return set() if n in read or not self.olds(n) else {n}.union(
            *(self.missed(old, read) for old in self.olds(n)))

    def under(self, *starts):
        """These and all that their writers relied on, later facts of the same reply included."""
        under, todo = set(starts), list(starts)
        while todo:
            n = todo.pop()
            new = (self.sources[n] | self.beside[n] - self.unread[n]) - under
            under |= new
            todo += new
        return under

    def known(self, n):
        return self.sources[n] | self.beside[n] - self.unread[n] | self.unlisted[n]

    def facts_changed(self, saved):
        return set().union(*(self.olds(n) for n in saved)) - self.drafts

    def saved_after(self, last, earlier, listed):
        """The writer of a reply knew this, and what it changes, when it wrote these before it."""
        for n in earlier:
            for fact in (*sorted(self.facts_changed([last]) - {n}, key=self.order.index), last):
                if fact == n or fact in self.known(n):
                    continue
                if self.news_to({fact}, self.known(n), n):
                    self.unread[n].add(fact)
                elif n in listed:
                    self.unlisted[n].add(fact)
                if n not in listed:
                    self.beside[n].add(fact)

    def news(self, n):
        """Whatever took the place of, or took back, anything under this."""
        under, todo = {n}, [n]
        while todo:
            new = self.known(todo.pop()) - under
            under |= new
            todo += new
        newer = {k for k in self.order if k in under or self.before(k) & under}
        return (newer | {self.notice[k] for k in newer if k in self.notice})

    def basis(self, known, opened, read, olds, uses):
        """What new words rest on, what else was read, and the changes not known to be read."""
        listed = olds | (known if uses is None else uses)
        read = read | {n for n in olds - opened if not listed & self.before(n)}
        both = lambda what, of: set().union(*(what(n, read) for n in of))
        sources = both(self.stands, listed)
        return sources, both(self.stands, known) - sources, both(self.missed, listed | known)

    def changes(self, n):
        """What changed under this that its own writer had not read. What one reply saved can lead
        back to itself, so start from nothing and go round until nothing is added."""
        if self.settled is None:
            found = dict.fromkeys(self.order, frozenset())
            while found != self.settled:
                self.settled = found
                found = {k: frozenset(self.changed(self.sources[k] | self.beside[k], k,
                                                   self.sources[k] | self.beside[k] - self.unread[k]))
                         for k in self.order}
            result, self.settled = found, None
            return result[n]
        return self.settled[n]

    def changed(self, sources, n=None, known=None):
        found = set()
        for s in sources:
            ends = set() if self.redone(s) else self.ends(s, skip=n)
            found |= ends | ({self.notice[s]} if s in self.notice else set())
            if not ends or n in self.replaced[s]:
                found |= self.changes(s)
        found |= {old for old, new in self.replaced.items()
                  if n in new and old not in sources and self.before(old) & sources}
        return found - (sources if known is None else known) - {n}

    def news_to(self, entries, sources, n=None):
        """Which of these change something among these sources, even if they were changed since."""
        found = self.changed(sources, n)
        return {i for i in entries if i in found or i not in sources and sources & self.before(i).union(
            *({k} | self.before(k) for k, notice in self.notice.items() if notice == i))}

    def state(self, n):
        if n in self.notice:
            return "withdrawn"
        if n in self.notice.values():
            return "withdrawal"
        return "replaced" if self.ends(n) else "on hold" if self.changes(n) else "current"


class RandomHistories(unittest.TestCase):
    def test_states_limits_and_leaks(self):
        seen_states = {}
        for seed in range(300):
            with self.subTest(seed=seed):
                self.history(random.Random(seed), seen_states)
        self.assertGreater(min(seen_states.get(s, 0) for s in
                               ("current", "replaced", "on hold", "withdrawn", "withdrawal")), 200)

    def history(self, rnd, seen_states):
        m, plain = Memory(":memory:"), Plain()
        owner = m.owner()
        for who, labels in ACCESS.items():
            owner.allow(who, labels)
        jobs, states, replying = {}, {}, None       # one reply at a time: it is saved as a whole
        for step in range(35):
            held = None
            who = rnd.choice("aabbc")
            if (who not in jobs) or rnd.random() < .3 and (not replying or replying is not jobs[who][4]):
                jobs[who] = (f"job{step}", set(), set(), [], [])
            job, opened, carried, written, sessions = jobs[who]
            if not sessions or rnd.random() < .1:   # connected again, or twice at once
                in_order = rnd.random() < .7
                sessions.append([m.session(who, job, in_order=in_order), in_order, set(), None, None])
            session = rnd.choice(sessions)
            s, in_order, read, reply, late = session
            if rnd.random() < .2:       # a reply with several calls begins, or ends
                if reply:
                    replying = None
                    reply.__exit__(None, None, None)
                    read |= late[0]
                    session[3:] = reply, late = None, None
                elif not replying:
                    replying = sessions
                    session[3:] = reply, late = s.reply(), (set(), opened | plain.own(job), [], set())
                    reply.__enter__()
                    without = set()
            visible = [n for n in plain.order if plain.sees(who, n)]
            pick = lambda: rnd.choice(visible[-8:])
            action = rnd.choice(["owner", "open", "open", "open", "add", "add", "replace", "replace", "again",
                                 "withdraw", "find"])
            if action == "owner" or not visible:
                labels = rnd.sample(["red", "blue"], rnd.choice([0, 0, 1, 2]))
                plain.put(owner.add(f"word fact {step}", labels=labels).number, "owner", labels)
            elif action == "open":
                n = pick()
                entry, near = s.open(n)
                opened.add(n)
                (late[0] if reply else read).add(n)
                carried |= plain.labels[n]
                self.unasked(near, plain, carried)
            elif action == "find":
                for e in s.find("word"):
                    carried |= plain.labels[e.number]
            elif action == "withdraw":
                n, by = pick(), rnd.choice([s, owner])
                try:
                    held = by.withdraw(n)
                except NotAllowed:
                    self.assertTrue(by is s and plain.author[n] != who or n in plain.notice.values())
                    continue
                notice = m.db.execute("select number from entry order by id desc").fetchone()[0]
                plain.put(notice, "?", plain.labels[n] | (carried if by is s else set()),
                          job=job if by is s else None)
                plain.notice[n] = notice
                if by is s:
                    if reply:
                        plain.saved_after(notice, late[2], late[3])
                    read.add(notice)
                    self.unasked(held.entries, plain, carried)
            else:
                again = action == "again" and written
                olds = [pick()] if action == "replace" or again and rnd.random() < .5 else []
                text = rnd.choice(written)[0] if again else f"word note {step}"
                draft = rnd.random() < .5
                uses = {pick() for _ in range(rnd.randrange(3))} if rnd.random() < .3 else None
                same = {w for t, w in written if t == text and w == max(
                    (w for t, w in written if t == text), key=plain.order.index)}
                repeat = same and all(c in plain.replaced[old] for old in olds for c in same)
                mine = {n for n in plain.order if plain.job[n] is job}
                named, credit = mine & set(olds), read if in_order else mine & opened
                known = (late[1] if reply else opened) | plain.own(job)
                own = set()
                if reply:       # what this reply changed, the rest of it may not have taken in
                    new = known - late[1]
                    old = {n for n in plain.facts_changed(new) if not plain.before(n) & set(olds)}
                    known |= old
                    own = new | old
                    credit = (credit | old - plain.news_to(old, late[1])) - plain.news_to(
                        new, (late[1] | old | set(olds) | (uses or set())) - new)
                for c in same if repeat else ():    # what changed since is no basis for the same words
                    known -= {k for k in plain.news(c) - plain.known(c) - own if plain.olds(k)}
                sources, unlisted, unread = plain.basis(
                    known, opened,
                    set().union(*(credit - plain.news(c) | plain.sources[c] | plain.beside[c] - plain.unread[c]
                                  for c in same)) if repeat
                    else named.union(credit, *(plain.unread[n] for n in named)),
                    set(olds), uses)
                for c in same if repeat else ():    # the same again does not take in what changed
                    unlisted = unlisted - plain.news_to(unlisted, plain.known(c), c)
                labels = carried.union(*(plain.labels[k] for k in olds))
                keep = repeat and not same & plain.notice.keys() and any((c in plain.drafts) == draft and sources <= plain.sources[c] | plain.beside[c] | {c} and labels <= plain.labels[c]
                           and all(old == c or c in plain.replaced[old] for old in olds) for c in same)
                try:
                    added = s.add(text, olds, draft=draft, uses=uses)
                except NotAllowed:
                    self.assertTrue(any(
                        plain.author[n] == "owner" or plain.ends(n) or n in plain.notice.values()
                        for n in olds))
                    continue
                n = added.number
                self.assertEqual(added.new, not keep)
                if keep:
                    self.assertEqual({n}, same)
                    plain.unread[n] |= unread & own
                    plain.unlisted[n] |= unlisted - {n}
                else:
                    stands = {c for c in same if plain.state(c) in ("current", "on hold")}
                    plain.put(n, who, labels.union(*(plain.labels[c] for c in same)), sources | same, job)
                    plain.unread[n], plain.unlisted[n] = unread, unlisted
                    carried |= plain.labels[n]
                    written.append((text, n))
                    for old in {*olds, *stands}:
                        plain.replaced[old].append(n)
                    if draft:
                        plain.drafts.add(n)
                if uses is None:
                    plain.beside[n] |= unread & own
                if reply:
                    if not draft:
                        plain.saved_after(n, late[2], late[3])
                    late[2].append(n)
                    if uses is None:
                        without.add(n)
                    if n not in without:        # one save without a list is enough
                        late[3].add(n)
                    else:
                        late[3].discard(n)
                read.add(n)
                self.assertEqual(added.state, plain.state(n))
                self.unasked((*added.closest, *added.held.entries), plain, carried)
                by, held = s, added.held
            before, states = states, self.compare(m, owner, plain, seen_states)
            if held:        # whoever made a change is told of all the work it put on hold
                now = {n for n in before if (before[n], states[n]) == ("current", "on hold")
                       and (by is not s or plain.sees(who, n))}
                self.assertLessEqual(len(now), held.total)
                if held.total == len(held.entries):
                    self.assertLessEqual(now, {e.number for e in held.entries})
        if replying:
            next(x[3] for x in replying if x[3]).__exit__(None, None, None)
        for n in rnd.sample(plain.order, 5):    # a change taken back leaves no trace
            if states[n] in ("current", "on hold"):
                change = owner.add("word fact undone", [n])
                now = {k for k in states if k != n and states[k] == "current"
                       and owner.open(k)[0].state == "on hold"}
                self.assertLessEqual(len(now), change.held.total)
                if change.held.total == len(change.held.entries):
                    self.assertLessEqual(now, {e.number for e in change.held.entries})
                owner.withdraw(change.number)
                self.assertEqual({k: owner.open(k)[0].state for k in states}, states)
        for who in ACCESS:
            s = m.session(who)
            for n in plain.order:
                reply = run(s, "open", {"number": n}) + run(s, "find", {"words": "word note fact"})
                hidden = {int(x) for x in re.findall(r"#(\d+)", reply.replace(f"#{n}.", ""))
                          if not plain.sees(who, int(x))}
                # A notice names the entry it takes back, which its reader could once see.
                hidden -= {t for t, notice in plain.notice.items() if plain.sees(who, notice)}
                self.assertEqual(hidden, set())
                if not plain.sees(who, n):
                    with self.assertRaises(NotFound):
                        s.open(n)
        m.close()

    def unasked(self, cards, plain, carried):
        """Cards nobody asked for show words only when that adds nothing to the job's limits."""
        for e in cards:
            self.assertEqual(e.text.startswith("(limited"), not plain.labels[e.number] <= carried)

    def compare(self, m, owner, plain, seen_states):
        states = {}
        with m._tx():
            for i, n in m.db.execute("select id, number from entry").fetchall():
                state = m._state("owner", i)[0]
                self.assertEqual((state, m._labels(i)), (plain.state(n), plain.labels[n]))
                seen_states[state] = seen_states.get(state, 0) + 1
                states[n] = state
        return states


if __name__ == "__main__":
    unittest.main()
