"""What may be released after a correction, with real files, reconnecting and two programs.

The first four checks came with an outside review."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent_memory import Memory, NotAllowed, NotFound

PROGRAM = """
import sys
from agent_memory import Memory
s = Memory(sys.argv[1]).session("planner", sys.argv[2])
for line in sys.stdin:
    command, *rest = eval(line)
    result = getattr(s, command)(*rest, **({"draft": True} if command == "add" else {}))
    print(result.number if command == "add" else "", flush=True)
"""


class Releases(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "memory.db"
        self.memory = Memory(self.path, create=True)
        self.addCleanup(lambda: self.memory.close())
        self.owner = self.memory.owner()
        self.owner.allow("planner")
        self.owner.allow("desk")
        self.job = self.memory.session("planner", "quote")

    def reconnect(self):
        self.memory.close()
        self.memory = Memory(self.path)
        self.owner = self.memory.owner()
        self.job = self.memory.session("planner", "quote")

    def fact(self, text, replaces=()):
        return self.memory.session("desk").add(text, replaces).number

    def released(self, number):
        try:
            with self.owner.release(number):
                return True
        except (NotAllowed, NotFound):
            return False

    def blocked(self, save):
        """Whether the save is refused, or saves something that cannot be released."""
        try:
            return not self.released(save().number)
        except (NotAllowed, NotFound):
            return True

    def program(self, job="quote"):
        p = subprocess.Popen([sys.executable, "-c", PROGRAM, str(self.path), job],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.stdin.close(), p.wait(), p.stdout.close()))

        def send(*call):
            p.stdin.write(repr(call) + "\n")
            p.stdin.flush()

        def ask(*call):
            send(*call)
            return p.stdout.readline().strip()
        ask.send, ask.read = send, lambda: p.stdout.readline().strip()
        return ask

    # From the review.

    def test_explicit_retry_after_withdrawal_and_reconnect(self):
        previous = self.memory.session("desk").add("Quote pending", draft=True).number
        four = self.job.add("Freight fee is 4").number
        original = self.job.add("Quote at 4", [previous], draft=True).number
        self.assertIn(four, self.owner.open(original)[0].rests_on)
        self.owner.withdraw(original)
        self.job.add("Freight fee is 5", [four])
        self.reconnect()
        self.assertTrue(self.blocked(lambda: self.job.add("Quote at 4", [previous], draft=True)))

    def test_draft_after_an_external_correction(self):
        three = self.job.add("Freight fee is 3").number
        four = self.job.add("Freight fee is 4", [three]).number
        five = self.owner.add("Freight fee is 5", [four]).number
        self.reconnect()
        stale = self.job.add("Quote prepared from the fee of 4", draft=True).number
        self.assertFalse(self.released(stale))
        self.assertIn(four, self.owner.open(stale)[0].rests_on)
        self.job.open(five)
        self.assertTrue(self.released(self.job.add("Quote at 5", [stale], draft=True).number))

    def test_later_change_to_a_restored_authored_fact(self):
        for who in ("untouched", "job", "owner"):       # who changes the fact and takes it back
            four = self.job.add(f"Freight fee is 4 ({who})").number
            if who != "untouched":
                by = self.job if who == "job" else self.owner
                by.withdraw(by.add(f"Freight fee is 5 ({who})", [four]).number)
            self.assertEqual(self.owner.open(four)[0].state, "current")
            draft = self.job.add(f"Quote using the fee of 4 ({who})", draft=True).number
            self.assertTrue(self.released(draft))
            six = self.owner.add(f"Freight fee is 6 ({who})", [four]).number
            self.assertFalse(self.released(draft))
            self.job.open(six)

    def test_explicit_retry_of_active_held_entry_returns_original(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        pending = self.job.add("Quote pending", draft=True).number
        original = self.job.add("Quote at 4", [pending], draft=True).number
        self.job.add("Freight fee is 5", [four])
        self.reconnect()
        retry = self.job.add("Quote at 4", [pending], draft=True)
        self.assertEqual((retry.new, retry.number, retry.state), (False, original, "on hold"))

    # Saves that are sent again.

    def test_a_save_whose_answer_was_lost_can_be_sent_again(self):
        self.job.open(self.fact("Freight fee is 4"))
        original = self.job.add("Quote at 4", draft=True).number
        self.reconnect()
        again = self.job.add("Quote at 4", draft=True)
        self.assertEqual((again.new, again.number), (False, original))
        self.assertTrue(self.released(original))

    def test_an_old_save_gets_no_credit_for_what_another_connection_opened(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        original = self.job.add("Quote at 4", draft=True).number
        five = self.fact("Freight fee is 5", [four])
        self.memory.session("planner", "quote").open(five)
        for reconnect in (False, True):
            if reconnect:
                self.reconnect()
            again = self.job.add("Quote at 4", draft=True)
            self.assertEqual((again.number, again.state), (original, "on hold"))

    def test_the_same_words_can_be_right_again_after_looking(self):
        four = self.fact("Freight fee is 4 and Northfield wins")
        self.job.open(four)
        first = self.job.add("Buy from Northfield", draft=True).number
        five = self.fact("Freight fee is 5 and Northfield still wins", [four])
        self.reconnect()
        self.job.open(five)
        again = self.job.add("Buy from Northfield", draft=True)
        self.assertTrue(again.new and again.number != first and self.released(again.number))

    def test_a_withdrawn_draft_comes_back_only_after_looking_at_why(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        first = self.job.add("Quote at 4", draft=True).number
        self.owner.withdraw(first, "Wrong customer")
        notice = self.memory.db.execute("select max(id), number from entry").fetchone()[1]
        with self.assertRaisesRegex(NotAllowed, f"#{first}.*#{notice}"):
            self.job.add("Quote at 4", draft=True)
        self.job.open(self.fact("Lunch is at noon"))     # not what it had to look at
        self.assertFalse(self.released(self.job.add("Quote at 4", draft=True).number))
        self.reconnect()
        self.job.open(notice)
        self.assertTrue(self.released(self.job.add("Quote at 4, right customer", draft=True).number))

    def test_the_same_save_from_two_programs_makes_one_entry(self):
        self.job.open(self.fact("Freight fee is 4"))
        programs = [self.program() for _ in range(4)]
        for ask in programs:
            ask("find", "nothing")
        for ask in programs:
            ask.send("add", "Quote at 4")
        self.assertEqual(len({ask.read() for ask in programs}), 1)

    # A first save that arrives late, from another program.

    def test_a_draft_written_before_a_correction_but_saved_after_it(self):
        for job, other in (("a", "a"), ("b", "c")):     # the correction is from the same job, or not
            tuesday = self.fact(f"The meeting is on Tuesday ({job})")
            late, prompt = self.program(job), self.program(other)
            late("open", tuesday)
            prompt("open", tuesday)
            thursday = self.memory.session("planner", other).add(
                f"The meeting is on Thursday ({job})", [tuesday]).number
            prompt("open", thursday)
            stale = int(late("add", f"Agenda for Tuesday ({job})"))
            self.assertFalse(self.released(stale))
            good = int(prompt("add", f"Agenda for Thursday ({job})"))
            self.assertTrue(self.released(good))
            late("open", thursday)
            self.assertTrue(self.released(int(late("add", f"Agenda, now for Thursday ({job})"))))
            self.owner.add(f"The meeting is on Friday ({job})", [thursday])
            self.assertFalse(self.released(good))

    def test_a_first_save_after_connecting_again_is_not_taken_to_know_a_correction(self):
        tuesday = self.fact("The meeting is on Tuesday")
        self.job.open(tuesday)
        thursday = self.job.add("The meeting is on Thursday", [tuesday]).number
        self.reconnect()
        late = self.job.add("Agenda for Tuesday", draft=True).number
        self.assertFalse(self.released(late))
        self.job.open(thursday)
        self.assertTrue(self.released(self.job.add("Agenda for Thursday", [late], draft=True).number))

    def test_a_late_draft_that_rests_on_the_change_through_another_draft(self):
        tuesday = self.fact("The meeting is on Tuesday")
        desk = self.memory.session("desk")
        desk.open(tuesday)
        agenda = desk.add("Agenda for Tuesday", draft=True).number
        self.job.open(agenda)
        thursday = self.fact("The meeting is on Thursday", [tuesday])
        self.memory.session("planner", "quote").open(thursday)
        self.assertFalse(self.released(self.job.add("Handout for Tuesday", draft=True).number))

    def test_an_unrelated_change_elsewhere_leaves_a_draft_usable(self):
        tuesday = self.fact("The meeting is on Tuesday")
        for job in ("quote", "other"):
            order = self.fact(f"Order 7 is for 10 ({job})")
            self.job.open(tuesday)
            s = self.memory.session("planner", job)
            s.open(order)
            s.add(f"Order 7 is for 12 ({job})", [order])
            draft = self.job.add(f"Agenda for Tuesday ({job})", draft=True).number
            self.assertTrue(self.released(draft))

    def test_a_client_that_may_overlap_calls_has_to_open_its_own_correction(self):
        s = self.memory.session("planner", "chat", in_order=False)
        four = self.fact("Freight fee is 4")
        s.open(four)
        five = s.add("Freight fee is 5", [four]).number
        quote = s.add("Quote at 4 or 5?")
        self.assertEqual(quote.state, "on hold")
        self.assertIn(f"#{five}", quote.why)
        s.open(five)
        quote = s.add("Quote at 5", [quote.number]).number
        self.assertTrue(self.released(quote))
        self.owner.add("Freight fee is 6", [five])
        self.assertFalse(self.released(quote))
        # Nor does it have to open what it saved for the correction to count.
        s = self.memory.session("planner", "chat2", in_order=False)
        tuesday = s.add("The meeting is on Tuesday").number
        s.add("The meeting is on Thursday", [tuesday])
        self.assertFalse(self.released(s.add("Agenda for Tuesday").number))


if __name__ == "__main__":
    unittest.main()
