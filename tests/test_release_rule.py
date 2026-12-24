"""Cases for RELEASE_RULE.md: its numbered points, its lists, and what Claude can be promised.

The example at the top of that page, with its repeats and late saves, has its own checks elsewhere.
Outside `Lists`, `DoneAgain` and `OneReply`, no draft comes with a list of the facts it uses, so
everything its writer opened or saved counts.

Where the page says that LeanAgent asks the owner first, the memory only hands over the change. The
question itself, and the second command that answers it, are tested in LeanAgent.

Written from the page, not from the code. When one fails, decide which of the two is wrong before
changing either. Each test is a short story that ends in `goes_out` or `waits`.
"""

import tempfile
import threading
import unittest
from pathlib import Path

from agent_memory import Memory, NotAllowed, NotFound


class Story(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "memory.db"
        self.memory = Memory(self.path, create=True)
        self.addCleanup(lambda: self.memory.close())
        self.owner = self.memory.owner()
        for name in ("writer", "helper"):
            self.owner.allow(name)
        self.writer = self.connect()

    def connect(self, job="agenda", **how):
        return self.memory.session("writer", job, **how)

    def fact(self, text, replaces=()):
        return self.owner.add(text, replaces).number

    def draft(self, text, replaces=(), by=None):
        return (by or self.writer).add(text, replaces, draft=True).number

    def goes_out(self, number, to=()):
        with self.owner.release(number, to) as text:
            self.assertTrue(text)

    def waits(self, number, to=()):
        with self.assertRaises((NotAllowed, NotFound), msg="It went out and should have waited"):
            with self.owner.release(number, to):
                pass

    def refused_or_waits(self, save):
        """Refusing the save is as good as saving it and making it wait."""
        try:
            number = save()
        except (NotAllowed, NotFound):
            return
        self.waits(number)

    def agenda(self):
        """A fact the writer opened, and a draft written after."""
        day = self.fact("The meeting is on Tuesday")
        self.writer.open(day)
        return day, self.draft("Agenda for Tuesday")


class Point1Behind(Story):
    def test_a_draft_with_nothing_changed_goes_out(self):
        self.goes_out(self.agenda()[1])

    def test_a_fact_the_writer_opened_changes(self):
        day, draft = self.agenda()
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)

    def test_a_fact_the_writer_saved_and_never_opened_changes(self):
        day = self.writer.add("The meeting is on Tuesday").number
        draft = self.draft("Agenda for Tuesday")
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)

    def test_it_changes_after_the_writer_opened_it_and_before_the_draft_is_saved(self):
        day = self.fact("The meeting is on Tuesday")
        self.writer.open(day)
        self.fact("The meeting is on Thursday", [day])
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday"))

    def test_the_same_when_the_writer_saved_the_fact_itself(self):
        day = self.writer.add("The meeting is on Tuesday").number
        self.fact("The meeting is on Thursday", [day])
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday"))

    def test_a_fact_the_writer_opened_and_nobody_says_it_was_not_used(self):
        parking = self.fact("Parking costs 4")
        self.writer.open(parking)
        _, draft = self.agenda()
        self.fact("Parking costs 5", [parking])
        self.waits(draft)

    def test_a_fact_two_steps_back_changes(self):
        day = self.fact("The meeting is on Tuesday")
        helper = self.memory.session("helper", "rooms")
        helper.open(day)
        room = helper.add("The blue room is free that day").number
        self.writer.open(room)
        draft = self.draft("Agenda: blue room")
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)

    def test_a_fact_behind_another_draft_changes(self):
        day, agenda = self.agenda()
        helper = self.memory.session("helper", "handout")
        helper.open(agenda)
        handout = self.draft("Handout for the agenda", by=helper)
        self.fact("The meeting is on Thursday", [day])
        self.waits(handout)

    def test_the_writers_own_correction_is_corrected(self):
        day = self.writer.add("The meeting is on Tuesday").number
        thursday = self.writer.add("The meeting is on Thursday", [day]).number
        draft = self.draft("Agenda for Thursday")
        self.goes_out(draft)
        self.fact("The meeting is on Friday", [thursday])
        self.waits(draft)

    def test_what_was_opened_before_reconnecting_still_counts(self):
        day = self.fact("The meeting is on Tuesday")
        self.writer.open(day)
        draft = self.draft("Agenda for Tuesday", by=self.connect())
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)

    def test_what_another_connection_of_the_same_job_opened_counts_too(self):
        day = self.fact("The meeting is on Tuesday")
        other = self.connect()
        self.writer.open(day)
        draft = self.draft("Agenda for Tuesday", by=other)
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)


class Lists(Story):
    """The writer reads the fee and the dock, and its draft lists only the dock."""

    def setUp(self):
        super().setUp()
        self.fee, self.dock = self.fact("The fee is 4"), self.fact("Pallets leave dock 2")
        self.writer.open(self.fee)
        self.writer.open(self.dock)
        self.note = self.listed("Dispatch note", [self.dock])

    def listed(self, text, uses, replaces=(), by=None):
        return (by or self.writer).add(text, replaces, draft=True, uses=uses).number

    def warnings(self, number, to=()):
        found = []
        with self.owner.release(number, to, warn=lambda was, now: found.append((was.text, now.text))):
            pass
        return found

    def test_a_listed_fact_changes(self):
        self.fact("Pallets leave dock 3", [self.dock])
        self.waits(self.note)

    def test_a_fact_that_was_read_but_not_listed_changes(self):
        self.fact("The fee is 5", [self.fee])
        self.assertEqual(self.warnings(self.note), [("The fee is 4", "The fee is 5")])
        self.goes_out(self.note)

    def test_it_is_withdrawn(self):
        self.owner.withdraw(self.fee, "No fee after all")
        self.assertEqual(self.warnings(self.note), [("The fee is 4", "No fee after all")])

    def test_nothing_that_was_read_has_changed(self):
        self.assertEqual(self.warnings(self.note), [])
        self.fact("Parking costs 5", [self.fact("Parking costs 4")])
        self.assertEqual(self.warnings(self.note), [])

    def test_the_change_is_taken_back(self):
        self.owner.withdraw(self.fact("The fee is 5", [self.fee]))
        self.assertEqual(self.warnings(self.note), [])

    def test_the_change_was_read_before_writing(self):
        self.writer.open(self.fact("The fee is 5", [self.fee]))
        self.assertEqual(self.warnings(self.listed("Second dispatch note", [self.dock])), [])

    def test_a_listed_fact_had_already_changed(self):
        self.fact("Pallets leave dock 3", [self.dock])
        self.refused_or_waits(lambda: self.listed("Second dispatch note", [self.dock]))

    def test_a_listed_draft_brings_the_facts_behind_it(self):
        handout = self.listed("Handout", [self.note], by=self.connect("handout"))
        self.goes_out(handout)
        self.fact("Pallets leave dock 3", [self.dock])
        self.waits(handout)

    def test_a_shorter_list_does_not_free_a_waiting_draft(self):
        self.fact("Pallets leave dock 3", [self.dock])
        self.refused_or_waits(lambda: self.listed("Dispatch note, tidier", [], [self.note]))

    def test_a_fact_only_seen_in_search_results_is_listed(self):
        other = self.connect("search")
        other.find("fee")
        quote = self.listed("Quote at 4", [self.fee], by=other)
        self.fact("The fee is 5", [self.fee])
        self.waits(quote)

    def test_a_note_behind_the_draft_left_a_fact_off_its_list(self):
        cost = self.writer.add("The total is 14", uses=[self.dock]).number
        quote = self.listed("Quote at 14", [cost], by=self.connect("quote"))
        self.fact("The fee is 5", [self.fee])
        self.assertEqual(self.warnings(quote), [("The fee is 4", "The fee is 5")])

    def test_leaving_a_fact_off_the_list_does_not_make_the_draft_less_private(self):
        self.owner.allow("writer", ["pay"])
        self.writer.open(self.owner.add("Sam earns 40", labels=["pay"]).number)
        self.waits(self.listed("Second dispatch note", [self.dock]), ["helper"])

    def test_a_listed_note_was_saved_after_another_note_that_changes(self):
        room = self.writer.add("The blue room is booked").number
        sign = self.writer.add("The sign points to the blue room").number
        draft = self.listed("Poster", [sign])
        self.fact("The red room is booked", [room])
        self.waits(draft)


class DoneAgain(Story):
    """A purchase or a quote, done again after a later reply of the same job has read the change."""

    def setUp(self):
        super().setUp()
        self.fee = self.fact("The fee is 4")
        self.writer.open(self.fee)

    def first(self, uses):
        """A draft, then the change to the fee, which the writer opens."""
        self.old = self.again("Buy from Northfield", uses)
        self.five = self.fact("The fee is 5", [self.fee])
        self.writer.open(self.five)

    def again(self, text, uses, replaces=()):
        return self.writer.add(text, replaces, draft=True, uses=uses).number

    def changes(self, number):
        self.goes_out(number)
        return [(was.text, now.text) for was, now in self.owner.unlisted_changes(number)]

    def test_the_same_words_that_name_the_old_draft_and_list_the_change(self):
        self.first([self.fee])
        new = self.again("Buy from Northfield", [self.five], [self.old])
        self.assertEqual(self.changes(new), [])
        self.waits(self.old)

    def test_the_same_words_that_do_not_name_the_old_draft(self):
        for listing in (True, False):
            with self.subTest(listing=listing):
                self.writer = self.connect(f"purchase-{listing}")
                self.fee = self.fact(f"The fee is 4, {listing}")
                self.writer.open(self.fee)
                self.first([self.fee] if listing else None)
                self.waits(self.again("Buy from Northfield", [self.five] if listing else None))

    def test_naming_the_old_draft_without_listing_the_change(self):
        for listed in ("nothing", "old-fee"):
            for text in ("Buy from Northfield", "A quote at 5"):
                with self.subTest(listed=listed, text=text):
                    self.writer = self.connect(f"{listed}-{len(text)}")
                    self.fee = self.fact(f"The fee is 4, {listed}, {text}")
                    self.writer.open(self.fee)
                    self.first([self.fee])
                    self.waits(self.again(text, [] if listed == "nothing" else [self.fee], [self.old]))

    def test_naming_the_old_draft_with_no_list(self):
        self.first(None)
        self.goes_out(self.again("Buy from Northfield", None, [self.old]))

    def test_other_words_that_name_no_draft_are_judged_by_their_own_list(self):
        self.first([self.fee])
        self.goes_out(self.again("A quote at 5", [self.five]))
        self.goes_out(self.again("A quote at 5, delivery included", []))
        self.waits(self.again("A quote at 5, before tax", [self.fee]))
        self.waits(self.old)

    def test_the_owner_is_asked_until_the_draft_is_done_again(self):
        """Then no more, even if it keeps the old words. The same words alone do not end it."""
        self.first([])
        change = [("The fee is 4", "The fee is 5")]
        self.assertEqual(self.changes(self.old), change)
        repeat = self.again("Buy from Northfield", [])
        self.assertEqual(self.changes(repeat), change)
        self.assertEqual(self.changes(self.again("Buy from Northfield", [], [repeat])), [])


class OneReply(Story):
    """One reply changes a fact its job had read and saves a draft, in either order. The model wrote
    both before it saw an answer to either."""

    def both_orders(self, change, uses=None):
        """The draft from each order, in a job of its own. The fact is one the job saved."""
        found = []
        for first in ("change", "draft"):
            writer = self.connect(first)
            with writer.reply():
                old = writer.add(f"The {first} meeting is at 7").number
            listed = None if uses is None else [old][:uses]
            save = lambda: writer.add("Arrive at 7", draft=True, uses=listed).number
            with writer.reply():
                if first == "change":
                    change(writer, old)
                    draft = save()
                else:
                    draft = save()
                    change(writer, old)
            found.append((writer, draft))
        return found

    @staticmethod
    def correct(writer, old):
        writer.add("The meeting is at 9", [old])

    def test_a_draft_with_no_list_waits_for_a_later_reply(self):
        for writer, draft in self.both_orders(self.correct):
            self.waits(draft)
            with writer.reply():
                again = writer.add("Arrive at 9", [draft], draft=True).number
            self.goes_out(again)

    def test_the_same_when_the_fact_was_opened(self):
        helper = self.memory.session("helper", "times")
        time = helper.add("The meeting is at 7").number
        with self.writer.reply():
            self.writer.open(time)
        with self.writer.reply():
            self.writer.add("The meeting is at 9", [time])
            draft = self.draft("Arrive at 7")
        self.waits(draft)

    def test_the_same_when_the_fact_is_withdrawn(self):
        for _, draft in self.both_orders(lambda writer, old: writer.withdraw(old)):
            self.waits(draft)

    def test_a_draft_that_lists_the_old_fact_waits(self):
        for _, draft in self.both_orders(self.correct, uses=1):
            self.waits(draft)

    def test_a_draft_that_left_it_off_its_list_only_brings_a_warning(self):
        for _, draft in self.both_orders(self.correct, uses=0):
            found = []
            with self.owner.release(draft, warn=lambda was, now: found.append(now.text)):
                pass
            self.assertEqual(found, ["The meeting is at 9"])

    def test_a_new_fact_from_the_same_reply_counts_in_either_order(self):
        for uses, draft_first in ((None, True), (None, False), ([], True), ([], False)):
            with self.subTest(uses=uses, draft_first=draft_first):
                writer = self.connect(f"{uses is None}-{draft_first}")
                save = lambda: writer.add("Menu for 12", draft=True, uses=uses).number
                with writer.reply():
                    draft = save() if draft_first else None
                    lunch = writer.add("Lunch is at 12").number
                    draft = draft or save()
                self.fact("Lunch is at 1", [lunch])
                if uses is None:
                    self.waits(draft)
                else:
                    self.goes_out(draft)
                    self.assertEqual(len(self.owner.unlisted_changes(draft)), 1)

    def test_a_fact_the_job_had_not_read_before_that_reply(self):
        """Not even when a note from another job, which the draft uses, left the fact off its list."""
        dock = self.fact("Pallets leave dock 2")
        helper = self.memory.session("helper", "costs")
        fee = helper.add("The fee is 4").number
        total = helper.add("The total is 14", uses=[dock]).number
        for uses in (None, [total]):
            with self.subTest(uses=uses):
                writer = self.connect(f"quote-{uses is None}")
                with writer.reply():
                    writer.open(total)
                with writer.reply():
                    five = writer.add("The fee is 5", [fee]).number
                    quote = writer.add("Quote at 14", draft=True, uses=uses).number
                if uses is None:
                    self.waits(quote)
                else:
                    self.goes_out(quote)
                    self.assertEqual(len(self.owner.unlisted_changes(quote)), 1)
                self.owner.withdraw(five)       # and the quote may say 5
                if uses is None:
                    self.waits(quote)
                else:
                    self.goes_out(quote)
                    self.assertEqual([was.text for was, _ in self.owner.unlisted_changes(quote)],
                                     ["The fee is 5"])

    def test_the_correction_is_later_taken_back(self):
        for writer, draft in self.both_orders(self.correct):
            [(_, nine)] = self.owner.why_held(draft)
            self.owner.withdraw(nine.number)
            self.waits(draft)       # it may say 9

    def draft_before_fact(self, uses, earlier=False):
        """A draft, and a fact saved after it: in the same reply, or in the next one."""
        writer = self.connect(f"{uses is None}-{earlier}")
        with writer.reply():
            draft = writer.add("Menu for 12", draft=True, uses=uses).number
            lunch = None if earlier else writer.add("Lunch is at 12").number
        if earlier:
            with writer.reply():
                lunch = writer.add("Lunch is at 12").number
        return draft, lunch

    def test_the_same_when_the_new_fact_is_withdrawn_and_for_work_based_on_the_draft(self):
        for uses in (None, []):
            with self.subTest(uses=uses):
                draft, lunch = self.draft_before_fact(uses)
                helper = self.memory.session("helper", f"handout-{uses is None}")
                helper.open(draft)
                handout = helper.add("Handout with the menu", draft=True, uses=[draft]).number
                self.owner.withdraw(lunch)
                for work in (draft, handout):
                    if uses is None:
                        self.waits(work)
                    else:
                        self.goes_out(work)
                        self.assertEqual(len(self.owner.unlisted_changes(work)), 1)

    def test_a_fact_from_a_later_reply_does_not_count_for_the_draft(self):
        for uses in (None, []):
            with self.subTest(uses=uses):
                draft, lunch = self.draft_before_fact(uses, earlier=True)
                self.fact("Lunch is at 1", [lunch])
                self.goes_out(draft)
                self.assertEqual(self.owner.unlisted_changes(draft), [])

    def test_a_new_fact_that_changes_nothing_does_not_hold_the_draft(self):
        with self.writer.reply():
            self.writer.add("Lunch is at 12")
            draft = self.draft("Menu")
        self.goes_out(draft)


class Point2Changed(Story):
    def test_a_fact_is_withdrawn(self):
        day, draft = self.agenda()
        self.owner.withdraw(day)
        self.waits(draft)

    def test_a_correction_is_taken_back(self):
        day, draft = self.agenda()
        thursday = self.fact("The meeting is on Thursday", [day])
        self.owner.withdraw(thursday)
        self.goes_out(draft)

    def test_one_of_two_corrections_is_taken_back(self):
        for which in ("first", "last"):
            with self.subTest(which):
                day = self.fact(f"The {which} meeting is on Tuesday")
                writer = self.connect(which)
                writer.open(day)
                draft = self.draft("Agenda for Tuesday", by=writer)
                thursday = self.fact(f"The {which} meeting is on Thursday", [day])
                friday = self.fact(f"The {which} meeting is on Friday", [thursday])
                self.owner.withdraw(thursday if which == "first" else friday)
                self.waits(draft)

    def test_a_draft_written_from_a_correction_that_is_taken_back(self):
        day, draft = self.agenda()
        thursday = self.fact("The meeting is on Thursday", [day])
        self.writer.open(thursday)
        newer = self.draft("Agenda for Thursday", [draft])
        self.owner.withdraw(thursday)
        self.waits(newer)

    def test_a_real_change_after_one_that_was_taken_back(self):
        for whose in ("own", "opened"):
            with self.subTest(whose):
                writer = self.connect(whose)
                by = writer if whose == "own" else self.owner
                day = by.add(f"The {whose} meeting is on Tuesday").number
                if whose == "opened":
                    writer.open(day)
                self.owner.withdraw(self.fact(f"The {whose} meeting is on Thursday", [day]))
                draft = self.draft("Agenda for Tuesday", by=writer)
                self.goes_out(draft)
                self.fact(f"The {whose} meeting is on Friday", [day])
                self.waits(draft)


class Point3Rewording(Story):
    def setUp(self):
        super().setUp()
        self.day, self.old = self.agenda()
        self.helper = self.memory.session("helper", "handout")
        self.helper.open(self.old)
        self.handout = self.draft("Handout for the agenda", by=self.helper)

    def test_only_the_newest_version_goes_out_and_other_work_carries_on(self):
        new = self.draft("Agenda for Tuesday, tidier", [self.old])
        self.waits(self.old)
        self.goes_out(new)
        self.goes_out(self.handout)

    def test_a_fact_changes_after_the_rewording(self):
        new = self.draft("Agenda for Tuesday, tidier", [self.old])
        self.fact("The meeting is on Thursday", [self.day])
        self.waits(new)
        self.waits(self.handout)

    def test_a_fact_only_the_new_version_saw_changes(self):
        lunch = self.fact("Lunch is at 12")
        self.writer.open(lunch)
        new = self.draft("Agenda for Tuesday with lunch", [self.old])
        self.fact("Lunch is at 1", [lunch])
        self.waits(new)
        self.goes_out(self.handout)

    def test_a_fact_takes_the_place_of_the_draft(self):
        new = self.draft("Agenda for Tuesday, tidier", [self.old])
        cancelled = self.fact("The meeting is cancelled", [new])
        self.waits(new)
        self.waits(self.handout)
        self.owner.withdraw(cancelled)
        self.goes_out(new)
        self.goes_out(self.handout)

    def test_the_draft_is_withdrawn(self):
        self.owner.withdraw(self.old)
        self.waits(self.old)
        self.waits(self.handout)

    def test_the_new_wording_is_withdrawn(self):
        new = self.draft("Agenda for Tuesday, tidier", [self.old])
        self.owner.withdraw(new)
        self.waits(new)
        self.goes_out(self.old)
        self.goes_out(self.handout)


class Point4Freeing(Story):
    def setUp(self):
        super().setUp()
        self.day, self.old = self.agenda()
        self.thursday = self.fact("The meeting is on Thursday", [self.day])

    def test_opening_the_change_then_saving_a_new_version(self):
        self.writer.open(self.thursday)
        new = self.draft("Agenda for Thursday", [self.old])
        self.goes_out(new)
        self.waits(self.old)

    def test_another_assistant_may_do_it(self):
        helper = self.memory.session("helper", "repair")
        helper.open(self.old)
        helper.open(self.thursday)
        self.goes_out(self.draft("Agenda for Thursday", [self.old], by=helper))

    def test_work_based_on_the_new_version_carries_on(self):
        self.writer.open(self.thursday)
        new = self.draft("Agenda for Thursday", [self.old])
        helper = self.memory.session("helper", "handout")
        helper.open(new)
        self.goes_out(self.draft("Handout for the agenda", by=helper))

    def test_the_change_is_a_withdrawal(self):
        self.owner.withdraw(self.thursday)
        self.owner.withdraw(self.day, "The meeting may not happen")
        why = self.owner.open(self.old)[0].why      # "... was withdrawn, see #1234567"
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday, tidier", [self.old]))
        self.writer.open(int(why.split("see #")[1]))
        self.goes_out(self.draft("Agenda, day to be decided"))

    def test_sending_the_old_save_again(self):
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday"))

    def test_rewording_it(self):
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday, tidier", [self.old]))

    def test_saving_it_as_a_copy(self):
        self.writer.open(self.old)
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday, copied"))

    def test_reconnecting_and_trying_again(self):
        again = self.connect()
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday", by=again))
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday, tidier", [self.old], by=again))

    def test_somebody_else_reading_the_change(self):
        self.memory.session("helper", "other").open(self.thursday)
        self.connect().open(self.thursday)
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday", [self.old]))

    def test_replacing_the_change_without_reading_it(self):
        writer = self.connect("quote")
        fee = writer.add("The fee is 4").number
        quote = self.draft("Quote at 4", by=writer)
        helper = self.memory.session("helper", "fees")
        helper.open(fee)
        change = helper.add("The fee is 5", [fee]).number
        self.waits(quote)
        self.refused_or_waits(lambda: self.draft("Quote at 4, tidier", [quote, change], by=writer))

    def test_the_draft_is_withdrawn_and_sent_again(self):
        self.owner.withdraw(self.old)
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday"))
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday", by=self.connect()))

    def test_opening_only_one_of_two_changes(self):
        room = self.fact("It is in the blue room")
        writer = self.connect("rooms")
        writer.open(self.thursday)
        writer.open(room)
        old = self.draft("Thursday, blue room", by=writer)
        friday = self.fact("The meeting is on Friday", [self.thursday])
        self.fact("It is in the red room", [room])
        writer.open(friday)
        self.refused_or_waits(lambda: self.draft("Friday, blue room", [old], by=writer))

    def test_it_changes_again_after_the_writer_opened_the_change(self):
        self.writer.open(self.thursday)
        self.fact("The meeting is on Friday", [self.thursday])
        self.refused_or_waits(lambda: self.draft("Agenda for Thursday", [self.old]))

class Point5WhoMaySee(Story):
    def setUp(self):
        super().setUp()
        self.owner.allow("writer", ["pay", "health"])
        self.owner.allow("half", ["pay"])
        self.owner.allow("both", ["pay", "health"])
        self.pay = self.owner.add("Sam earns 40", labels=["pay"]).number
        self.leave = self.owner.add("Sam is on sick leave", labels=["health"]).number

    def test_every_reader_must_be_allowed_everything_behind_it(self):
        self.writer.open(self.pay)
        self.writer.open(self.leave)
        draft = self.draft("Plan for the team")
        self.goes_out(draft, ["both"])
        for reader in ("half", "helper"):
            self.waits(draft, [reader])
        self.waits(draft, ["both", "half"])

    def test_it_reaches_through_other_work_and_new_versions(self):
        self.writer.open(self.pay)
        first = self.draft("Plan for the team")
        other = self.connect("summary")
        other.open(first)
        summary = self.draft("Summary", by=other)
        self.goes_out(summary, ["half"])
        self.waits(summary, ["helper"])
        tidier = self.draft("Plan for the team, tidier", [first], by=self.connect("later"))
        self.goes_out(tidier, ["half"])
        self.waits(tidier, ["helper"])

    def test_the_owner_opens_it_up(self):
        self.writer.open(self.pay)
        draft = self.draft("Plan for the team")
        self.owner.widen(draft, "pay")
        self.goes_out(draft, ["helper"])

    def test_a_reader_loses_access(self):
        self.writer.open(self.pay)
        draft = self.draft("Plan for the team")
        self.goes_out(draft, ["half"])
        self.owner.allow("half")
        self.waits(draft, ["half"])

    def test_a_new_version_is_more_private(self):
        first = self.draft("Plan for the team")
        helper = self.memory.session("helper", "handout")
        helper.open(first)
        handout = self.draft("Handout", by=helper)
        self.writer.open(self.pay)
        self.draft("Plan for the team, tidier", [first])
        self.waits(handout)


class Point6Moment(Story):
    def test_an_approval_before_the_change_does_not_count(self):
        day, draft = self.agenda()
        self.goes_out(draft)
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)

    def test_nothing_changes_while_it_goes_out(self):
        day, draft = self.agenda()
        done = threading.Event()

        def correct():
            other = Memory(self.path)
            try:
                other.owner().add("The meeting is on Thursday", [day])
                done.set()
            finally:
                other.close()

        thread = threading.Thread(target=correct)
        with self.owner.release(draft):
            thread.start()
            self.assertFalse(done.wait(0.3))
        thread.join()
        self.assertTrue(done.is_set())
        self.waits(draft)


class Point7OwnersFacts(Story):
    def test_the_assistant_cannot_replace_or_take_back_a_fact_the_owner_saved(self):
        day, draft = self.agenda()
        with self.assertRaises(NotAllowed):
            self.writer.add("The meeting is on Thursday", [day])
        with self.assertRaises(NotAllowed):
            self.writer.withdraw(day)
        self.assertEqual(self.owner.open(day)[0].state, "current")
        self.goes_out(draft)
        self.assertEqual(self.owner.unlisted_changes(draft), [])

    def test_the_owner_corrects_it(self):
        day, draft = self.agenda()
        self.fact("The meeting is on Thursday", [day])
        self.waits(draft)


class Point8NothingElse(Story):
    def test_a_fact_the_writer_never_saw_changes(self):
        _, draft = self.agenda()
        self.fact("Parking costs 5", [self.fact("Parking costs 4")])
        self.goes_out(draft)

    def test_a_fact_from_another_job_changes(self):
        parking = self.fact("Parking costs 4")
        self.connect("parking").open(parking)
        _, draft = self.agenda()
        self.fact("Parking costs 5", [parking])
        self.goes_out(draft)

    def test_a_fact_first_opened_after_the_draft_changes(self):
        _, draft = self.agenda()
        parking = self.fact("Parking costs 4")
        self.writer.open(parking)
        self.fact("Parking costs 5", [parking])
        self.goes_out(draft)

    def test_a_fact_first_saved_after_the_draft_changes(self):
        _, draft = self.agenda()
        parking = self.writer.add("Parking costs 4").number
        self.fact("Parking costs 5", [parking])
        self.goes_out(draft)

    def test_a_draft_done_twice_is_withdrawn_and_another_draft_carries_on(self):
        first = self.draft("Menu")
        second = self.draft("Menu, tidier", [first])
        seats = self.draft("Seating plan")
        self.owner.withdraw(second)
        self.goes_out(seats)

    def test_sending_a_good_save_twice(self):
        _, draft = self.agenda()
        self.assertEqual(self.draft("Agenda for Tuesday"), draft)
        self.goes_out(draft)


class Programs(Story):
    """What can be promised when several programs share a job, or Claude is connected directly."""

    def test_two_programs_sharing_a_job(self):
        day = self.writer.add("The meeting is on Tuesday").number
        other = self.connect()
        thursday = other.add("The meeting is on Thursday", [day]).number
        self.refused_or_waits(lambda: self.draft("Agenda for Tuesday"))
        self.goes_out(self.draft("Agenda for Thursday", by=other))
        self.writer.open(thursday)
        self.goes_out(self.draft("Agenda for Thursday, checked"))

    def test_claude_must_open_its_own_correction(self):
        claude = self.connect("chat", in_order=False)
        day = claude.add("The meeting is on Tuesday").number
        thursday = claude.add("The meeting is on Thursday", [day]).number
        self.refused_or_waits(lambda: claude.add("Agenda for Tuesday").number)
        claude.open(thursday)
        self.goes_out(claude.add("Agenda for Thursday").number)

    def test_claude_and_a_fact_it_opened(self):
        claude = self.connect("chat", in_order=False)
        day = self.fact("The meeting is on Tuesday")
        claude.open(day)
        agenda = claude.add("Agenda for Tuesday").number
        self.fact("The meeting is on Thursday", [day])
        self.waits(agenda)

    def test_claude_and_a_fact_it_saved(self):
        claude = self.connect("chat", in_order=False)
        day = claude.add("The meeting is on Tuesday").number
        agenda = claude.add("Agenda for Tuesday").number
        self.fact("The meeting is on Thursday", [day])
        self.waits(agenda)


    def test_claude_reads_a_change_and_saves_again(self):
        claude = self.connect("chat", in_order=False)
        day = self.fact("The meeting is on Tuesday")
        claude.open(day)
        agenda = claude.add("Agenda for Tuesday").number
        claude.open(self.fact("The meeting is on Thursday", [day]))
        self.refused_or_waits(lambda: claude.add("Agenda for Tuesday, late").number)
        first = claude.add("Agenda for Thursday", [agenda]).number
        self.waits(first)
        self.goes_out(claude.add("Agenda for Thursday, checked", [first]).number)

    def test_claude_and_unrelated_work(self):
        claude = self.connect("chat", in_order=False)
        day = self.fact("The meeting is on Tuesday")
        claude.open(day)
        note = claude.add("The printer needs paper").number
        self.fact("The meeting is on Thursday", [day])
        self.waits(note)


class NotCaught(Story):
    """What the page says the rule does not catch. If one of these starts to wait, update the page."""

    def test_a_new_fact_that_replaces_nothing(self):
        _, draft = self.agenda()
        self.fact("The meeting has moved to Thursday")
        self.goes_out(draft)

    def test_a_correction_that_is_taken_back_and_entered_again(self):
        day, draft = self.agenda()
        thursday = self.fact("The meeting is on Thursday", [day])
        self.waits(draft)
        self.owner.withdraw(thursday)
        friday = self.fact("The meeting is on Friday")
        self.goes_out(draft)
        self.assertEqual(self.owner.unlisted_changes(draft), [])
        self.fact("The meeting is on Friday after all", [day, friday])      # now it says what it replaces
        self.waits(draft)

    def test_claude_saves_an_old_text_after_opening_its_own_correction(self):
        claude = self.connect("chat", in_order=False)
        day = claude.add("The meeting is on Tuesday").number
        claude.open(claude.add("The meeting is on Thursday", [day]).number)
        self.goes_out(claude.add("Agenda for Tuesday").number)

    def test_a_mistake_fixed_only_in_a_draft(self):
        _, agenda = self.agenda()
        helper = self.memory.session("helper", "handout")
        helper.open(agenda)
        handout = self.draft("Handout copying the mistake", by=helper)
        self.draft("Agenda for Tuesday, mistake fixed", [agenda])
        self.goes_out(handout)

    def test_a_fact_only_seen_in_search_results_when_nobody_says_it_was_used(self):
        day = self.fact("The meeting is on Tuesday")
        self.writer.find("meeting")
        draft = self.draft("Agenda for Tuesday")
        self.fact("The meeting is on Thursday", [day])
        self.goes_out(draft)

if __name__ == "__main__":
    unittest.main()
