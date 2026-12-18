"""Click through the injury check like a user would (no photo, no browser needed).

Run:  python manage.py test triage
"""

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from triage import engine


class FlowTests(TestCase):
    def start(self, who: str = "me", category: str = "burned"):
        self.client.post(reverse("triage:who"), {"who": who})
        self.client.post(reverse("triage:what"), {"category": category})

    def answer_danger(self, reply: str = "no"):
        page = self.client.get(reverse("triage:danger"))
        ids = [check.id for check in page.context["checks"]]
        return self.client.post(reverse("triage:danger"), dict.fromkeys(ids, reply))

    def test_danger_yes_goes_to_emergency(self):
        self.start()
        self.assertRedirects(self.answer_danger("yes"), reverse("triage:emergency"))

    def test_emergency_page_shows_what_to_do_for_the_danger_they_named(self):
        self.start(category="bitten")
        page = self.client.get(reverse("triage:danger"))
        replies = {check.id: "yes" if check.id == "snake" else "no" for check in page.context["checks"]}
        self.client.post(reverse("triage:danger"), replies)
        page = self.client.get(reverse("triage:emergency"))
        self.assertContains(page, "suck it or put ice on it")
        self.assertNotContains(page, "allergy pen")

    def test_answering_again_replaces_old_danger_answers(self):
        self.start(category="bitten")
        self.answer_danger("yes")
        self.answer_danger("no")
        self.assertNotContains(self.client.get(reverse("triage:emergency")), "suck it or put ice on it")

    def test_danger_not_sure_also_goes_to_emergency(self):
        self.start()
        self.assertRedirects(self.answer_danger("not_sure"), reverse("triage:emergency"))

    def test_full_burn_check_reaches_advice(self):
        self.start()
        self.assertRedirects(self.answer_danger("no"), reverse("triage:photo"))
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        for _ in range(30):  # answer "no" until the advice appears
            page = self.client.get(reverse("triage:question"))
            if page.status_code == 302:
                break
            self.client.post(reverse("triage:question"), {"question": page.context["question"].id, "reply": "no"})
        page = self.client.get(reverse("triage:result"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Most likely")

    def test_undo_brings_back_the_same_question(self):
        self.start()
        self.answer_danger("no")
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        first = self.client.get(reverse("triage:question")).context["question"].id
        self.client.post(reverse("triage:question"), {"question": first, "reply": "yes"})
        self.client.post(reverse("triage:undo"), {"last": first})
        self.client.post(reverse("triage:undo"), {"last": first})  # a double-tap must not undo more
        self.assertEqual(self.client.get(reverse("triage:question")).context["question"].id, first)

    def test_known_bite_skips_guessing(self):
        self.start(category="bitten")
        self.assertRedirects(self.answer_danger("no"), reverse("triage:which_bite"))
        self.client.post(reverse("triage:which_bite"), {"injury": "dog_bite"})
        self.assertContains(self.client.get(reverse("triage:likely")), "Dog bite")

    def test_skip_to_advice_says_it_stopped_early(self):
        self.start()
        self.answer_danger("no")
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        self.assertContains(self.client.get(reverse("triage:result")), "We stopped early")

    def test_skipping_before_warning_signs_is_never_home_care(self):
        for category in ("fell", "hit", "cut"):
            self.start(category=category)
            self.answer_danger("no")
            self.client.post(reverse("triage:photo"), {"skip": "1"})
            self.assertNotContains(self.client.get(reverse("triage:result")), "care for this at home")

    def test_danger_check_cannot_be_skipped(self):
        self.start(category="cut")
        self.assertRedirects(self.client.post(reverse("triage:photo"), {"skip": "1"}), reverse("triage:what"))
        self.assertRedirects(self.client.post(reverse("triage:which_bite"), {"injury": "snake_bite"}), reverse("triage:what"))

    def test_old_session_starts_over_instead_of_crashing(self):
        session = self.client.session
        session["check"] = {"child": False, "scores": {"gone_injury": 1.0}, "answers": {}}
        session.save()
        self.assertRedirects(self.client.get(reverse("triage:question")), reverse("triage:who"))

    def test_pages_without_a_check_send_you_to_the_start(self):
        self.assertRedirects(self.client.get(reverse("triage:question")), reverse("triage:who"))

    def test_injury_pages(self):
        self.assertContains(self.client.get(reverse("triage:injury_list")), "Dog bite")
        self.assertEqual(self.client.get(reverse("triage:injury_page", args=["nope"])).status_code, 404)


class ReasonsTests(SimpleTestCase):
    """The "why we said this" lines on the result page."""

    def test_only_warning_signs_that_counted_are_listed(self):
        check = engine.start(category="burned")
        engine.answer(check, "heat", "yes")  # not a warning sign
        engine.answer(check, "burn_big", "yes")
        engine.answer(check, "blisters", "not_sure")
        engine.answer(check, "special_place", "no")
        texts = engine.reasons(check)
        self.assertEqual([unsure for _, unsure in texts], [False, True])
        self.assertIn("palm", texts[0][0])

    def test_no_why_lines_under_home_care(self):
        check = engine.start(category="burned")
        engine.answer(check, "heat", "yes")
        engine.answer(check, "blisters", "yes")  # 1 point: not enough to leave home care
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "no")
        found = engine.result(check)
        self.assertEqual(found.urgency, "home")
        self.assertEqual(found.reasons, [])

    def test_child_line_only_when_age_raised_the_urgency(self):
        def finished(child: bool) -> engine.Result:
            check = engine.start(known_injury="burn_small", child=child)
            while (question := engine.next_question(check)) is not None:
                engine.answer(check, question.id, "no")
            return engine.result(check)

        self.assertTrue(finished(child=True).child_careful)
        self.assertFalse(finished(child=False).child_careful)

    def test_no_child_line_when_an_adult_gets_the_same_advice(self):
        # why: warning signs not asked yet raise everyone to doctor_today, so age changed nothing
        found = engine.result(engine.start(known_injury="burn_small", child=True))
        self.assertEqual(found.urgency, "doctor_today")
        self.assertFalse(found.child_careful)
