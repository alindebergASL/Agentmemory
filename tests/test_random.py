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

    def put(self, n, who, labels, sources=(), job=None):
        self.order.append(n)
        self.author[n], self.labels[n], self.sources[n] = who, set(labels), set(sources)
        self.replaced[n], self.job[n] = [], job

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

    def own(self, job, draft):
        """What the job did: its changes and, for a draft, its facts. Not its past drafts."""
        return {n for n in self.order if self.job[n] is job
                and (self.change(n) or draft and n not in self.drafts)
                and not (n in self.drafts and (self.replaced[n] or n in self.notice))}

    def before(self, n):
        """Everything this took the place of, however long ago."""
        olds = {old for old, new in self.replaced.items() if n in new}
        return olds.union(*map(self.before, olds))

    def basis(self, job, opened, seen, olds, draft):
        """What new words rest on. What the job did, but this session cannot have seen, can
        add to that, but not as the answer to why something is on hold."""
        own = self.own(job, draft)
        basis = (opened | own) & seen | olds
        heard = own - basis - set(self.notice.values())
        for n in heard:
            basis |= self.before(n) & self.own(job, True) - heard
        for n in filter(heard.__contains__, self.order):
            if n not in self.changed(basis):
                basis.add(n)
        return basis

    def changes(self, n):
        return self.changed(self.sources[n], n)

    def changed(self, sources, n=None):
        found = set()
        for s in sources:
            ends = set() if self.redone(s) else self.ends(s, skip=n)
            found |= ends | ({self.notice[s]} if s in self.notice else set())
            if not ends or n in self.replaced[s]:
                found |= self.changes(s)
        return found - sources - {n}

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
        jobs, states = {}, {}
        for step in range(35):
            held = None
            who = rnd.choice("aabbc")
            if (who not in jobs) or rnd.random() < .3:
                jobs[who] = (f"job{step}", set(), set(), [], [])
            job, opened, carried, written, sessions = jobs[who]
            if not sessions or rnd.random() < .1:   # connected again, or twice at once
                in_order = rnd.random() < .7
                sessions.append((m.session(who, job, in_order=in_order), in_order,
                                 set(opened), set()))
            s, in_order, seen, looked = rnd.choice(sessions)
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
                for past in (opened, seen, looked):
                    past.add(n)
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
                if by is s and in_order:
                    seen.add(notice)
                if by is s:
                    self.unasked(held.entries, plain, carried)
            else:
                again = action == "again" and written
                olds = [pick()] if action == "replace" or again and rnd.random() < .5 else []
                text = rnd.choice(written)[0] if again else f"word note {step}"
                draft = rnd.random() < .5
                same = {w for t, w in written if t == text and w == max(
                    (w for t, w in written if t == text), key=plain.order.index)}
                sources = (plain.basis(job, opened, seen, set(olds), draft) if not same else
                           looked | set(olds) | {plain.notice.get(w) for w in same} & seen)
                labels = carried.union(*(plain.labels[k] for k in olds),
                                       *(plain.labels[k] for k in sources & plain.own(job, True)))
                keep = any((c in plain.drafts) == draft and sources <= plain.sources[c] | {c} and labels <= plain.labels[c]
                           and all(old == c or c in plain.replaced[old] for old in olds) for c in same)
                try:
                    added = s.add(text, olds, draft=draft)
                except NotAllowed:
                    self.assertTrue(keep and same & plain.notice.keys() or any(
                        plain.author[n] == "owner" or plain.ends(n) or n in plain.notice.values()
                        for n in olds))
                    continue
                n = added.number
                self.assertEqual(added.new, not keep)
                if keep:
                    self.assertEqual({n}, same)
                    self.assertFalse(same & plain.notice.keys())
                else:
                    stands = {c for c in same if plain.state(c) in ("current", "on hold")}
                    plain.put(n, who, labels.union(*(plain.labels[c] for c in same)), sources | same, job)
                    written.append((text, n))
                    for old in {*olds, *stands}:
                        plain.replaced[old].append(n)
                    if draft:
                        plain.drafts.add(n)
                if in_order:
                    seen.add(n)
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
