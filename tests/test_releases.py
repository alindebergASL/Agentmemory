"""What may be released after a correction, with real files, reconnecting and two programs.

The first four checks came with an outside review."""
import itertools
import sqlite3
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
        again = self.job.add("Buy from Northfield", draft=True)     # it could be the first save, sent again
        self.assertEqual((again.number, again.state), (first, "on hold"))
        again = self.job.add("Buy from Northfield", [first], draft=True)
        self.assertTrue(again.new and self.released(again.number))
        late = self.job.add("Buy from Northfield", [first], draft=True)
        self.assertEqual((late.new, late.number), (False, again.number))

    def test_a_withdrawn_draft_comes_back_only_after_looking_at_why(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        first = self.job.add("Quote at 4", draft=True).number
        self.owner.withdraw(first, "Wrong customer")
        notice = self.memory.db.execute("select max(id), number from entry").fetchone()[1]
        again = self.job.add("Quote at 4", draft=True)
        self.assertEqual((again.state, self.owner.why_held(again.number)[0][1].number), ("on hold", notice))
        self.job.open(self.fact("Lunch is at noon"))     # not what it had to look at
        self.assertFalse(self.released(self.job.add("Quote at 4", draft=True).number))
        self.reconnect()
        self.job.open(notice)
        self.assertFalse(self.released(self.job.add("Quote at 4", draft=True).number))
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

    def test_what_another_program_in_the_conversation_opened_counts_unless_the_draft_has_a_list(self):
        tuesday, order = self.fact("The meeting is on Tuesday"), self.fact("Order 7 is for 10")
        self.job.open(tuesday)
        helper = self.memory.session("planner", "quote")
        helper.open(order)
        helper.add("Order 7 is for 12", [order])
        self.assertFalse(self.released(self.job.add("Agenda for Tuesday", draft=True).number))
        self.assertTrue(self.released(self.job.add("Agenda: Tuesday", draft=True, uses=[tuesday]).number))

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


    # The third outside review, and the calls of one reply.

    def test_a_new_draft_in_words_used_before_rests_on_what_the_job_saved(self):
        self.job.add("Quote freight fee 4", draft=True)
        pending = self.memory.session("desk").add("Freight quote pending", draft=True).number
        fee = self.job.add("Confirmed freight fee is 4").number
        quote = self.job.add("Quote freight fee 4", [pending], draft=True).number
        self.assertTrue(self.released(quote))
        self.owner.add("Confirmed freight fee is 5", [fee])
        self.assertFalse(self.released(quote))

    def test_replacing_a_card_gives_no_credit_for_a_change_that_was_not_opened(self):
        s = self.memory.session("planner", "chat", in_order=False)
        four = self.fact("Fee 4 for ground freight to the north depot")
        s.add("Fee 5 for ground freight to the north depot", [s.find("ground freight")[0].number])
        late = s.add("Quote freight fee 4")
        self.assertFalse(self.released(late.number))
        self.assertEqual(self.owner.why_held(late.number)[0][0].number, four)

    def test_calls_of_one_reply_were_all_written_before_any_was_answered(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        five = self.fact("Freight fee is 5", [four])
        for uses in (None, [four], [five]):
            with self.job.reply():
                self.job.open(five)
                late = self.job.add(f"Quote at 4 ({uses})", draft=True, uses=uses)
            self.assertFalse(self.released(late.number))
            self.job = self.memory.session("planner", "quote")
        with self.job.reply():
            self.job.open(five)
        with self.job.reply():
            self.assertTrue(self.released(self.job.add("Quote at 5", [late.number], draft=True).number))

    def test_a_draft_does_not_know_what_its_own_reply_changes_whichever_comes_first(self):
        cases = itertools.product(("opened", "saved", "behind"), ("replace", "withdraw"), (True, False))
        for number, (known, how, draft_first) in enumerate(cases):
            with self.subTest(known=known, how=how, draft_first=draft_first):
                job = self.memory.session("planner", f"job{number}")
                other = self.memory.session("planner", f"other{number}")
                fee = (job if known == "saved" else other).add("Freight fee is 4").number
                if known == "opened":
                    job.open(fee)
                elif known == "behind":     # it read only a note based on the fee
                    job.open(other.add("Landed cost is 104", uses=[fee]).number)

                def change():
                    job.withdraw(fee) if how == "withdraw" else job.add("Freight fee is 5", [fee])

                def write():
                    drafts.append(job.add("Quote at 4", draft=True).number)
                    drafts.append(job.add("Cost note at 4").number)
                    drafts.append(job.add("Quote that lists nothing", draft=True, uses=[]).number)
                drafts = []
                with job.reply():
                    for call in (write, change) if draft_first else (change, write):
                        call()
                self.assertEqual(list(map(self.released, drafts)), [False, False, True])
                self.assertEqual(len(self.owner.unlisted_changes(drafts[2])), 1)    # it only warns
                with job.reply():
                    later = [job.add("Quote at 5", drafts[:1], draft=True).number,
                             job.add("Another quote at 5", draft=True).number]
                self.assertTrue(all(map(self.released, later)))

    def test_a_rewrite_does_not_know_a_change_to_what_the_old_draft_used(self):
        for listed, draft_first in itertools.product((False, True), repeat=2):
            with self.subTest(listed=listed, draft_first=draft_first):
                name = f"{listed}-{draft_first}"
                other, job = (self.memory.session("planner", f"{who}-{name}") for who in ("other", "job"))
                seven = other.add(f"Meet at 7 {name}").number
                old = other.add(f"Join us at 7 {name}", draft=True, uses=[seven]).number
                new = []

                def rewrite():
                    new.append(job.add(f"Do join us at 7 {name}", [old], draft=True,
                                       uses=[old] if listed else None).number)
                with job.reply():       # it opens both only now, so it has read neither
                    job.open(old)
                    job.open(seven)
                    nine = lambda: job.add(f"Meet at 9 {name}", [seven])
                    for call in (rewrite, nine) if draft_first else (nine, rewrite):
                        call()
                self.assertFalse(self.released(new[0]))
                with job.reply():
                    new.append(job.add(f"Join us at 9 {name}", new[:1], draft=True).number)
                self.assertTrue(self.released(new[1]))

    def test_a_draft_does_not_know_a_change_its_reply_makes_to_a_fact_first_read_there(self):
        """In all orders of opening the fact, or not opening it, changing it and writing."""
        orders = [*itertools.permutations(("open", "change", "write")),
                  ("change", "write"), ("write", "change")]
        for number, (order, how) in enumerate(itertools.product(orders, ("correct", "withdraw"))):
            with self.subTest(order=order, how=how):
                fee = self.memory.session("planner", f"fee{number}").add(f"Freight is 4 ({number})").number
                job, drafts, made = self.memory.session("planner", f"job{number}"), [], []

                def write():
                    drafts.append(job.add("Total 104", draft=True).number)
                    drafts.append(job.add("Total 104 with a list", draft=True, uses=[]).number)

                def change():
                    if how == "withdraw":
                        job.withdraw(fee)
                    else:
                        made.append(job.add(f"Freight is 5 ({number})", [fee]).number)
                calls = {"open": lambda: job.open(fee), "change": change, "write": write}
                with job.reply():
                    for call in order:
                        try:
                            calls[call]()
                        except NotFound:        # it was just withdrawn
                            pass
                self.assertEqual(list(map(self.released, drafts)), [False, True])
                self.assertEqual(len(self.owner.unlisted_changes(drafts[1])), 1)
                if made:    # the drafts may say 4 or 5, so taking the 5 back does not settle it
                    self.owner.withdraw(made[0])
                    self.assertEqual(list(map(self.released, drafts)), [False, True])
                    [(was, _)] = self.owner.unlisted_changes(drafts[1])
                    [(held, notice)] = self.owner.why_held(drafts[0])
                    self.assertEqual({was.number, held.number}, {made[0]})
                    with job.reply():       # the same words again settle nothing either
                        job.open(notice.number)
                    with job.reply():
                        self.assertEqual(job.add("Total 104", draft=True).number, drafts[0])
                    self.assertFalse(self.released(drafts[0]))
                    with job.reply():
                        again = job.add("Total 104", drafts[:1], draft=True).number
                    self.assertTrue(self.released(again))

    def test_a_correction_in_place_of_one_that_its_reply_took_back_is_current(self):
        four = self.job.add("Freight is 4").number
        five = self.job.add("Freight is 5", [four]).number
        other = self.memory.session("planner", "other")
        other.open(four)
        with other.reply():
            other.withdraw(five)
            six = other.add("Freight is 6", [four])
            quote = other.add("Quote at 4", draft=True).number
        self.assertEqual(six.state, "current")
        self.assertFalse(self.released(quote))

    def test_a_change_beside_one_note_is_not_taken_as_known_by_work_built_on_it(self):
        dock = self.job.add("The load uses dock 2").number
        with self.job.reply():
            note = self.job.add("Trucks go to dock 2").number
            self.job.withdraw(dock)
        later = self.memory.session("planner", "later")
        with later.reply():
            plan = later.add("Plan for the trucks", draft=True).number
            later.add("The plan follows the truck note", uses=[note])
        self.assertFalse(self.released(plan))

    def test_somebody_else_reading_a_change_does_not_clear_it(self):
        four = self.fact("Freight is 4")
        total = self.memory.session("desk").add("Total is 104", uses=[four]).number
        five = self.fact("Freight is 5", [four])
        seen = self.memory.session("desk").add("Pricing acknowledged", uses=[five]).number
        for opened in (False, True):
            for order in (1, -1):
                job, saved = self.memory.session("planner"), {}
                if opened:
                    job.open(five)
                calls = [lambda: saved.update(quote=job.add("Quote", draft=True).number),
                         lambda: job.add("Billing", uses=[total, seen])]
                with job.reply():
                    for call in calls[::order]:
                        call()
                self.assertEqual(self.released(saved["quote"]), opened)
        job = self.memory.session("planner", "again")       # nor do the same words once more
        job.open(total)
        job.open(seen)
        self.assertFalse(self.released(job.add("Quote", draft=True).number))
        job.open(five)
        self.assertFalse(self.released(job.add("Quote", draft=True).number))

    def test_a_repeat_with_a_list_does_not_loosen_a_draft_without_one(self):
        for change in ("correct", "new"):
            for order in itertools.permutations(("none", "empty", "fact")):
                with self.subTest(change=change, order=order):
                    four = self.fact(f"Freight is 4 {change} {order}")
                    job, saved = self.memory.session("planner"), {}
                    job.open(four)
                    calls = {"none": lambda: job.add("Quote", draft=True),
                             "empty": lambda: job.add("Quote", draft=True, uses=[]),
                             "fact": lambda: job.add(f"Freight {change} {order}",
                                                     [four] if change == "correct" else [])}
                    with job.reply():
                        for name in order:
                            saved[name] = calls[name]().number
                    if change == "new":
                        self.owner.add(f"Freight is 6 {order}", [saved["fact"]])
                    last = max("none", "empty", key=order.index)
                    self.assertFalse(self.released(saved[last]))

    def test_the_owner_can_check_and_release_in_one_step(self):
        """LeanAgent compares what the owner was shown with what stands now, and releases, inside
        one reply() of the owner. Nobody else can write in between."""
        four = self.fact("Freight is 4")
        self.job.open(four)
        quote = self.job.add("Quote", draft=True, uses=[]).number
        self.owner.add("Freight is 5", [four])
        other = Memory(self.path)
        self.addCleanup(other.close)
        other.db.execute("pragma busy_timeout = 1")
        with self.owner.reply():
            with self.assertRaises(sqlite3.OperationalError):
                other.owner().add("Freight is 6", [four])
            self.assertEqual(self.owner.open(quote)[0].state, "current")
            self.assertEqual(self.owner.why_held(quote), [])
            self.assertEqual(len(self.owner.unlisted_changes(quote)), 1)
            with self.owner.release(quote) as text:
                self.assertEqual(text, "Quote")

    def test_a_reply_is_saved_as_a_whole_or_not_at_all(self):
        four = self.fact("Freight is 4")
        self.job.open(four)
        quote = self.job.add("Quote at 4", draft=True).number
        five = self.job.add("Freight is 5", [four]).number
        other = Memory(self.path)
        self.addCleanup(other.close)
        other.db.execute("pragma busy_timeout = 1")
        self.assertFalse(self.released(quote))
        with self.assertRaises(KeyboardInterrupt):
            with self.job.reply():
                self.job.withdraw(five)
                gone = self.job.add("Freight is 6", [four]).number
                with self.assertRaises(sqlite3.OperationalError):       # others wait
                    other.owner().open(quote)
                raise KeyboardInterrupt
        self.assertEqual(self.owner.open(five)[0].state, "current")
        self.assertFalse(self.released(quote))
        with self.assertRaises(NotFound):
            self.owner.open(gone)
        # The place in the log is used again. Its new entry was not read by this job.
        six = self.owner.add("Freight is 6", [five]).number
        self.assertFalse(self.released(self.job.add("Quote at 5", draft=True).number))
        self.job.open(six)
        self.assertTrue(self.released(self.job.add("Quote at 6", draft=True).number))
        with self.job.reply(), self.assertRaises(NotAllowed):
            with self.memory.session("planner").reply():
                pass

    def test_nothing_changes_while_the_owner_is_warned(self):
        listed, left = self.fact("Subtotal is 100"), self.fact("Freight is 4")
        self.job.open(listed)
        self.job.open(left)
        quote = self.job.add("Quote", draft=True, uses=[listed]).number
        self.owner.add("Freight is 5", [left])
        with self.assertRaises(NotAllowed):
            with self.owner.release(quote, warn=lambda was, now: self.owner.add("101", [listed])):
                self.fail("released")
        self.assertEqual(self.owner.open(listed)[0].state, "current")
        self.assertTrue(self.released(quote))

    def test_one_change_to_two_facts_shows_both(self):
        room, hour = self.fact("Room 2"), self.fact("Starts at 9")
        self.job.open(room)
        self.job.open(hour)
        held = self.job.add("Room 2 at 9", draft=True).number
        warned = self.job.add("Three badges", draft=True, uses=[]).number
        self.owner.add("Room 4 at 10", [room, hour])
        for changes in (self.owner.why_held(held), self.owner.unlisted_changes(warned)):
            self.assertEqual([(was.text, now.text) for was, now in changes],
                             [("Room 2", "Room 4 at 10"), ("Starts at 9", "Room 4 at 10")])

    def one_reply(self, name, order):
        """A total, the fee under it and a dock plan with a list, saved by one reply in this order."""
        job, saved = self.memory.session("planner", name), {}
        with job.reply():
            for what in order:
                saved[what] = job.add(f"{what} {name}", uses=[] if what == "dock" else None,
                                      draft=what == "dock").number
        return job, saved

    def test_facts_saved_by_one_reply_count_the_same_in_any_order(self):
        for order in itertools.permutations(("total", "fee", "dock")):
            for uses in (True, False):
                with self.subTest(order=order, uses=uses):
                    name = "-".join(order) + f"-{uses}"
                    _, saved = self.one_reply(name, order)
                    later = self.memory.session("planner", f"later-{name}")
                    later.open(saved["total"])
                    quote = later.add(f"Quote {name}", draft=True,
                                      uses=[saved["total"]] if uses else None).number
                    self.assertTrue(self.released(quote))
                    told = self.owner.add(f"new fee {name}", [saved["fee"]])
                    self.assertFalse(self.released(quote))
                    self.assertLessEqual({saved["total"], quote}, {e.number for e in told.held.entries})
                    self.assertLessEqual({saved["total"], quote}, {e.number for e in self.owner.held()})
                    self.assertTrue(self.released(saved["dock"]))       # it gave a list
                    self.assertEqual(len(self.owner.unlisted_changes(saved["dock"])), 1)
                    later.open(told.number)
                    total = later.add(f"new total {name}", [saved["total"]]).number
                    self.assertTrue(self.released(total))
                    self.owner.withdraw(told.number)

    def test_a_later_reply_is_not_linked(self):
        with self.job.reply():
            menu = self.job.add("Lunch menu").number
        with self.job.reply():
            fee = self.job.add("Freight fee is 4").number
        self.fact("Freight fee is 5", [fee])
        self.assertTrue(self.released(menu))

    def test_a_repeat_gives_back_the_entry_and_keeps_every_warning(self):
        for repeat_first in (True, False):
            with self.subTest(repeat_first=repeat_first):
                name = f"repeat-{repeat_first}"
                dock = self.fact(f"dock 2 {name}")
                job = self.memory.session("planner", name)
                with job.reply():
                    job.open(dock)
                save = lambda: job.add(f"Charge 4 {name}", draft=True, uses=[]).number
                with job.reply():
                    quote = save()
                three = self.owner.add(f"dock 3 {name}", [dock]).number
                with job.reply():
                    job.open(three)
                fee = []
                for _ in range(2):      # and the whole reply once more
                    with job.reply():
                        note = lambda: fee.append(job.add(f"Freight 4 {name}").number)
                        for call in (save, note) if repeat_first else (note, save):
                            call()
                    self.assertEqual(save(), quote)
                self.assertEqual(*fee)
                five = self.owner.add(f"Freight 5 {name}", [fee[0]]).number
                self.assertTrue(self.released(quote))
                self.assertEqual([(was.number, now.number) for was, now in self.owner.unlisted_changes(quote)],
                                 [(dock, three), (fee[0], five)])

    def test_a_file_from_before_these_links_opens_and_gets_them(self):
        old = self.job.add("Freight fee is 4").number
        quote = self.job.add("Quote at 4", draft=True).number
        self.fact("Freight fee is 5", [old])
        self.memory.db.execute("drop table beside")
        again = Memory(self.path)
        self.addCleanup(again.close)
        self.assertEqual(again.owner().open(quote)[0].state, "on hold")
        job = again.session("planner", "new")
        with job.reply():
            total = job.add("Total is 14").number
            fee = job.add("Fee is 4").number
        again.owner().add("Fee is 5", [fee])
        self.assertEqual(again.owner().open(total)[0].state, "on hold")

    def test_a_new_fact_does_not_hold_a_draft_from_the_same_reply(self):
        self.job.open(self.fact("Freight fee is 4"))
        with self.job.reply():
            dock = self.job.add("The load uses dock 2").number
            note = self.job.add("Pallets leave dock 2", draft=True).number
        self.assertTrue(self.released(note))
        self.fact("The load uses dock 3", [dock])
        self.assertFalse(self.released(note))

    def test_what_a_reply_opens_is_not_taken_to_be_used_in_that_reply(self):
        fee = self.fact("Freight fee is 4")
        with self.job.reply():
            self.job.open(fee)
            note = self.job.add("Pallets leave dock 2 Tuesday", draft=True).number
        self.fact("Freight fee is 5", [fee])
        self.assertTrue(self.released(note))

    def test_a_list_decides_what_holds_a_draft_and_the_rest_only_warns(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        quote = self.job.add("Quote at 4", draft=True, uses=[four]).number
        note = self.job.add("Pallets leave dock 2 Tuesday", draft=True, uses=[]).number
        warned = []
        warn = lambda was, now: warned.append((was.text, now.text))
        with self.owner.release(note, warn=warn):
            self.assertEqual(warned, [])
        five = self.fact("Freight fee is 5", [four])
        self.assertFalse(self.released(quote))
        self.assertEqual([(was.number, now.number) for was, now in self.owner.why_held(quote)], [(four, five)])
        with self.owner.release(note, warn=warn):
            self.assertEqual(warned, [("Freight fee is 4", "Freight fee is 5")])
        self.job.open(five)     # a change it had read before writing is no news
        fixed = self.job.add("Quote at 5", [quote], draft=True, uses=[five]).number
        with self.owner.release(fixed, warn=lambda *_: self.fail("warned")):
            pass

    def test_work_built_on_a_note_is_held_when_the_fact_under_the_note_changes(self):
        for listed in (False, True):
            uses = lambda *numbers: {"uses": numbers} if listed else {}
            job = self.memory.session("planner", f"cost{listed}")
            fee = job.add(f"Freight fee is 4 ({listed})").number
            cost = job.add(f"Landed cost is 104 ({listed})", **uses(fee)).number
            total = job.add(f"Ten pallets come to 1040 ({listed})", **uses(cost)).number
            offers = [job.add(f"Offer: 1040 ({listed})", draft=True, **uses(total)).number]
            later = self.memory.session("planner", f"later{listed}")
            later.open(total)
            offers.append(later.add(f"Offer again: 1040 ({listed})", draft=True, **uses(total)).number)
            self.assertTrue(all(map(self.released, offers)))
            self.owner.add(f"Freight fee is 5 ({listed})", [fee])
            self.assertFalse(any(map(self.released, offers)))

    def test_a_fact_left_off_the_list_of_a_note_still_warns_about_work_built_on_it(self):
        fee = self.job.add("Freight fee is 4").number
        cost = self.job.add("Landed cost is 104", uses=[]).number
        later = self.memory.session("planner", "later")
        later.open(cost)
        offer = later.add("Offer: 104", draft=True, uses=[cost]).number
        self.assertEqual(self.owner.unlisted_changes(offer), [])
        five = self.owner.add("Freight fee is 5", [fee]).number
        self.assertTrue(self.released(offer))
        self.assertEqual([(a.number, b.number) for a, b in self.owner.unlisted_changes(offer)], [(fee, five)])

    def test_a_list_cannot_leave_out_what_a_held_draft_rested_on(self):
        four = self.fact("Freight fee is 4")
        self.job.open(four)
        quote = self.job.add("Quote at 4", draft=True).number
        self.fact("Freight fee is 5", [four])
        self.assertFalse(self.released(self.job.add("Quote at 4, tidier", [quote], draft=True, uses=[]).number))

    def test_a_list_does_not_loosen_the_limits(self):
        self.owner.allow("planner", ["pay"])
        self.job.open(self.owner.add("Sam earns 40", labels=["pay"]).number)
        note = self.job.add("Pallets leave dock 2 Tuesday", draft=True, uses=[]).number
        self.assertEqual(self.owner.open(note)[0].labels, ("pay",))

    def test_replacing_a_change_does_not_show_that_it_was_read(self):
        four = self.job.add("Freight fee is 4").number
        quote = self.job.add("Quote at 4", draft=True).number
        desk = self.memory.session("desk")
        desk.open(four)
        five = desk.add("Freight fee is 5", [four]).number
        self.assertFalse(self.released(self.job.add("Quote at 4, tidier", [quote, five], draft=True).number))

    def test_the_limits_of_an_entry_it_replaced_stay_with_the_job(self):
        self.owner.allow("planner", ["pay"])
        pay = self.memory.session("desk").add("Sam earns 40").number
        self.owner.allow("desk", ["pay"])
        limited = self.memory.session("desk", labels=["pay"]).add("Sam earns 41", [pay]).number
        self.job.add("Sam earns 42", [limited])
        note = self.job.add("Pallets leave dock 2 Tuesday", draft=True, uses=[]).number
        self.assertEqual(self.owner.open(note)[0].labels, ("pay",))

    def test_overlapping_calls_need_a_second_look(self):
        """The same through a client that says nothing about what was read when."""
        for first in ("retry", "late", "rewrite"):
            job = lambda: self.memory.session("planner", first, in_order=False)
            four = self.fact(f"Freight fee is 4 ({first})")
            job().open(four)
            quote = job().add("Quote at 4").number if first != "late" else None
            job().open(self.fact(f"Freight fee is 5 ({first})", [four]))
            saved = (job().add("Quote at 5", [quote]) if first == "rewrite" else job().add("Quote at 4"))
            self.assertFalse(self.released(saved.number))
            if first == "retry":    # given back from before the change was opened, so it shows nothing
                saved = job().add("Quote at 5", [saved.number])
                self.assertFalse(self.released(saved.number))
            again = job().add("Quote at 5", [saved.number]).number
            self.assertTrue(self.released(again))
            self.fact(f"Freight fee is 6 ({first})", [self.owner.why_held(saved.number)[0][1].number])
            self.assertFalse(self.released(again))

if __name__ == "__main__":
    unittest.main()
