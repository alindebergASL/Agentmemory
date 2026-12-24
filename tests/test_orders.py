"""Every reply of up to three calls, in every order, on a small memory. No rule is written down here,
only this: the calls of one reply were written together, so their order must not change whether a
draft can go out or needs a warning, and a job stopped partway must leave nothing behind."""
import itertools
import unittest

from agent_memory import Memory, NotAllowed, NotFound

# kind, text, what it replaces or names, its list
CALLS = {
    "open the 4": ("open", "", "four", None),
    "open the 5": ("open", "", "five", None),
    "new fact": ("add", "Deposit is 10", None, None),
    "correct the 4": ("add", "Freight is 6", "four", None),
    "correct the 5": ("add", "Freight is 7", "five", None),
    "take back the 5": ("withdraw", "", "five", None),
    "draft": ("draft", "Quote 104", None, None),
    "draft, empty list": ("draft", "Quote 104", None, []),
    "draft on the 4": ("draft", "Quote 104", None, ["four"]),
    "draft on the total": ("draft", "Quote 104", None, ["total"]),
    "note": ("add", "Plain note", None, None),
    "note on the total and a note that knows the 5": ("add", "Billing", None, ["total", "known"]),
}


class Stopped(Exception):
    pass


class Orders(unittest.TestCase):
    def test_a_new_job(self):
        self.every_reply("new")

    def test_the_job_that_saved_both_fees_connected_again(self):
        self.every_reply("fees")

    def every_reply(self, job):
        for size in (1, 2, 3):
            for names in itertools.combinations(CALLS, size):
                results = {self.play(job, order) for order in itertools.permutations(names)} - {None}
                self.assertLessEqual(len(results), 1, names)

    def test_the_same_words_again_never_need_less(self):
        """A draft, then a correction, then the same draft once more, without saying what it replaces.
        Whatever the job read in between, a wait must stay a wait and a warning must not go away."""
        lists = (None, [], ["sub"], ["total"], ["four"], ["five"])
        for read, by_job, then, how in itertools.product(
                (["four", "sub"], ["total"], ["total", "sub"]), (False, True),
                ([], ["five"], ["known"], ["five", "known"], ["four", "five"]),
                ("same connection", "connected again", "calls may overlap")):
            for first, second in itertools.product(lists[:-1], lists):
                m, numbers = Memory(":memory:"), {}
                self.addCleanup(m.close)
                m.owner().allow("p")
                other = m.session("p", "a")
                for name, text, uses in (("four", "Freight is 4", []), ("sub", "Subtotal is 100", [])):
                    numbers[name] = other.add(text, uses=uses).number
                numbers["total"] = other.add("Total is 104", uses=[numbers["sub"]]).number
                s = m.session("p", "b", in_order=how != "calls may overlap")
                listed = lambda uses: None if uses is None else [numbers[u] for u in uses]
                for n in read:
                    s.open(numbers[n])
                draft = s.add("Quote 104", draft=True, uses=listed(first)).number
                numbers["five"] = (s if by_job else m.owner()).add("Freight is 5", [numbers["four"]]).number
                numbers["known"] = m.session("p", "c").add("Seen", uses=[numbers["five"]]).number
                if how == "connected again":
                    s = m.session("p", "b")
                before = self.verdict(m, draft)
                for n in then:
                    s.open(numbers[n])
                with s.reply():
                    draft = s.add("Quote 104", draft=True, uses=listed(second)).number
                self.assertGreaterEqual(self.verdict(m, draft), before, (
                    read, by_job, then, how, first, second))

    def verdict(self, m, draft):
        """0 if it may go out, 1 with a warning, 2 if it waits."""
        if m.owner().open(draft)[0].state != "current":
            return 2
        return int(bool(m.owner().unlisted_changes(draft)))

    def play(self, job, order):
        """Whether the last draft waits, needs a warning or is free. None if a call is refused."""
        m = Memory(":memory:")
        self.addCleanup(m.close)
        m.owner().allow("p")
        numbers = {}
        for name, by, opened, text, replaces, uses in (
                ("four", "fees", [], "Freight is 4", [], []),
                ("total", "b", ["four"], "Total is 104", [], ["four"]),
                ("old", "c", ["four"], "Old quote 104", [], ["four"]),
                ("five", "fees", ["four"], "Freight is 5", ["four"], []),
                ("known", "d", ["five"], "Pricing acknowledged", [], ["five"])):
            s = m.session("p", by)
            for n in opened:
                s.open(numbers[n])
            numbers[name] = s.add(text, [numbers[n] for n in replaces], draft=name == "old",
                                  uses=[numbers[n] for n in uses]).number
        before = list(m.db.iterdump())
        with self.assertRaises(Stopped):
            with (s := m.session("p", job)).reply():
                try:
                    self.carry_out(s, numbers, order)
                except (NotFound, NotAllowed):
                    pass
                raise Stopped
        self.assertEqual(list(m.db.iterdump()), before)
        s = m.session("p", job)
        try:
            with s.reply():
                draft = self.carry_out(s, numbers, order)
        except (NotFound, NotAllowed):
            return None
        if draft is None:
            return None
        if m.owner().open(draft)[0].state != "current":
            return "waits"
        return "warns" if m.owner().unlisted_changes(draft) else "free"

    def carry_out(self, s, numbers, order):
        draft = None
        for kind, text, target, uses in map(CALLS.get, order):
            if kind == "open":
                s.open(numbers[target])
            elif kind == "withdraw":
                s.withdraw(numbers[target])
            else:
                n = s.add(text, [numbers[target]] if target else [], draft=kind == "draft",
                          uses=None if uses is None else [numbers[u] for u in uses]).number
                draft = n if kind == "draft" else draft
        return draft


if __name__ == "__main__":
    unittest.main()
