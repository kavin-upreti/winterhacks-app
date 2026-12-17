"""Click through the injury check like a user would (no photo, no browser needed).

Run:  python manage.py test triage
"""

from django.test import TestCase
from django.urls import reverse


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
