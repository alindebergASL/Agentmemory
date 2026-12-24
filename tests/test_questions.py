"""An assistant can ask to change what the owner wrote. Only the owner's yes changes it."""
import unittest

from agent_memory import Memory, NotAllowed, NotFound, run


class Questions(unittest.TestCase):
    def setUp(self):
        self.memory = Memory(":memory:")
        self.addCleanup(self.memory.close)
        self.owner = self.memory.owner()
        self.owner.allow("desk")
        self.four = self.owner.add("Freight is 4").number
        self.other = self.owner.add("Dock 2 is open").number
        self.old = self.write("old", [self.four], "Quote at 4", [self.four])
        self.dispatch = self.write("dock", [self.other], "Use dock 2", [self.other])

    def job(self, name):
        return self.memory.session("desk", name, asks=True)

    def write(self, job, opens, text, uses):
        s = self.job(job)
        with s.reply():
            for n in opens:
                s.open(n)
        with s.reply():
            return s.add(text, draft=True, uses=uses).number

    def ask(self, text="Freight is 5"):
        s = self.job("chat")
        with s.reply():
            s.open(self.four)
        with s.reply():
            return s, s.add(text, [self.four]).number

    def state(self, n):
        return self.owner.open(n)[0].state

    def test_a_question_is_as_limited_as_the_entry_it_asks_about_though_its_job_never_opened_it(self):
        self.owner.allow("desk", ["plan"])
        self.owner.allow("other")
        price = self.owner.add("Price is 4", labels=["plan"]).number
        s = self.job("told")
        with s.reply():
            asked = s.add("Price is 5", [price]).number
        self.assertEqual(self.owner.open(asked)[0].labels, ("plan",))
        with self.assertRaises(NotFound):
            self.memory.session("other").open(asked)

    def hinges(self, n):
        return [q.number for q in self.owner.hinges_on(n)]

    def test_asking_changes_nothing_but_marks_what_it_touches(self):
        _, q = self.ask()
        self.assertEqual((self.state(self.four), self.state(q)), ("current", "unconfirmed"))
        self.assertIn(f"#{q}", self.owner.open(self.four)[0].why)
        self.assertEqual(self.state(self.old), "current")
        self.assertEqual(self.hinges(self.old), [q])
        self.assertEqual(self.hinges(self.dispatch), [])
        self.assertEqual([x.number for x in self.owner.questions()], [q])   # trying left nothing

    def test_a_question_does_not_touch_a_draft_that_read_the_entry_and_did_not_list_it(self):
        note = self.write("note", [self.four], "Pallets leave Tuesday", [])
        _, q = self.ask()
        self.assertEqual(self.hinges(note), [])
        self.owner.answer(q, True)
        self.assertEqual((self.state(note), len(self.owner.unlisted_changes(note))), ("current", 1))

    def test_yes_holds_the_old_quote_and_leaves_the_new_one(self):
        s, q = self.ask()
        with s.reply():
            new = s.add("Quote at 5", draft=True, uses=[q]).number
        self.assertEqual(self.hinges(new), [q])
        five = self.owner.answer(q, True)
        self.assertEqual(self.owner.open(five)[0].author, "owner")
        self.assertEqual([self.state(n) for n in (self.four, q, self.old, new, self.dispatch)],
                         ["replaced", "replaced", "on hold", "current", "current"])
        self.assertEqual(self.owner.unlisted_changes(new), [])
        self.owner.add("Freight is 6", [five])      # and it follows the owner's entry from here on
        self.assertEqual(self.state(new), "on hold")

    def test_no_leaves_the_old_quote_and_holds_the_new_one(self):
        s, q = self.ask()
        with s.reply():
            new = s.add("Quote at 5", draft=True).number
        self.owner.answer(q, False)
        self.assertEqual([self.state(n) for n in (self.four, q, self.old, new)],
                         ["current", "withdrawn", "current", "on hold"])
        self.assertEqual(self.hinges(self.old), [])

    def test_the_owners_own_wording_is_news_to_everyone(self):
        s, q = self.ask()
        with s.reply():
            new = s.add("Quote at 5", draft=True, uses=[q]).number
        self.owner.answer(q, True, "Freight is 5.50")
        self.assertEqual(self.state(new), "on hold")

    def test_a_draft_from_the_same_reply_waits_whichever_came_first(self):
        for order in (0, 1):
            for uses in (None, [self.four]):
                with self.subTest(order=order, uses=uses):
                    self.setUp()
                    s = self.job("chat")
                    with s.reply():
                        s.open(self.four)
                    with s.reply():
                        if order:
                            q = s.add("Freight is 5", [self.four]).number
                        n = s.add("Quote at 4 again", draft=True, uses=uses and [self.four]).number
                        if not order:
                            q = s.add("Freight is 5", [self.four]).number
                    self.assertEqual(self.hinges(n), [q])
                    self.owner.answer(q, True)
                    self.assertEqual(self.state(n), "on hold")

    def test_a_later_job_that_read_only_the_old_fact_waits_after_yes(self):
        _, q = self.ask()
        late = self.write("late", [self.four], "Quote at 4, later", [self.four])
        self.assertEqual(self.hinges(late), [q])
        self.owner.answer(q, True)
        self.assertEqual(self.state(late), "on hold")

    def test_an_assistant_cannot_answer_or_get_round_it(self):
        s, q = self.ask()
        self.assertFalse(hasattr(s, "answer"))
        with s.reply():
            again = s.add("Freight is 7", [q]).number       # rewording asks anew
        self.assertEqual([x.number for x in self.owner.questions()], [again])
        self.assertEqual([w.number for w in self.owner.questions()[0].was], [self.four])
        self.assertEqual(self.state(self.four), "current")
        with self.assertRaises(NotAllowed):
            self.owner.answer(q, True)
        five = self.owner.answer(again, True)
        with s.reply():
            s.add("Freight is 1", [five])
        self.assertEqual(self.state(five), "current")

    def test_a_change_the_owner_makes_meanwhile_settles_it(self):
        s, q = self.ask()
        with s.reply():
            new = s.add("Quote at 5", draft=True, uses=[q]).number
        self.owner.add("Freight is 6", [self.four])
        self.assertEqual(self.owner.questions(), [])
        self.assertEqual([self.state(self.old), self.state(new)], ["on hold", "on hold"])

    def test_without_asks_it_is_refused_as_before(self):
        s = self.memory.session("desk", "plain")
        with self.assertRaises(NotAllowed):
            s.add("Freight is 5", [self.four])

    def test_the_tool_says_what_happened(self):
        s = self.job("chat")
        said = run(s, "add", {"text": "Freight is 5", "replaces": [self.four]})
        self.assertIn("asked to confirm", said)
        self.assertEqual(said, run(s, "add", {"text": "Freight is 5", "replaces": [self.four]}))
        self.assertEqual(len(self.owner.questions()), 1)


if __name__ == "__main__":
    unittest.main()
