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
