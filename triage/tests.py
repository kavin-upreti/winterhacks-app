"""Click through the injury check like a user would (no photo, no browser needed).

Run:  python manage.py test triage
"""

from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from triage import content, engine, speech, understand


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

    def test_danger_no_rules_out_electric_and_chemical_burns(self):
        self.start(category="burned")
        self.answer_danger("no")
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        ruled_out = self.client.session["check"]["start_with"]["ruled_out"]
        self.assertEqual(sorted(ruled_out), ["burn_chemical", "burn_electric"])

    def test_danger_page_explains_itself_and_shows_hints(self):
        self.start(category="cut")
        page = self.client.get(reverse("triage:danger"))
        self.assertContains(page, "More questions about the injury come after this")
        self.assertContains(page, "heavy bleeding that doesn&#x27;t slow down")

    def test_danger_not_sure_also_goes_to_emergency(self):
        self.start()
        self.assertRedirects(self.answer_danger("not_sure"), reverse("triage:emergency"))

    def test_full_burn_check_reaches_advice(self):
        self.start()
        # why: a photo can only say "burn", which they already told us, so burns skip the photo step
        self.assertRedirects(self.answer_danger("no"), reverse("triage:question"))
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

    def test_known_bite_still_asks_its_warning_signs(self):
        self.start(category="bitten")
        self.answer_danger("no")
        self.client.post(reverse("triage:which_bite"), {"injury": "dog_bite"})
        self.assertEqual(self.client.get(reverse("triage:question")).context["question"].id, "bite_deep")

    def test_bite_picker_hides_snake_after_danger_no(self):
        self.start(category="bitten")
        self.answer_danger("no")
        bites = [bite.id for bite in self.client.get(reverse("triage:which_bite")).context["bites"]]
        self.assertNotIn("snake_bite", bites)
        self.assertIn("dog_bite", bites)

    def test_unknown_bite_only_considers_bites(self):
        self.start(category="bitten")
        self.answer_danger("no")
        self.client.post(reverse("triage:which_bite"), {"injury": "unknown"})
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        ruled_out = self.client.session["check"]["start_with"]["ruled_out"]
        self.assertIn("burn_small", ruled_out)
        self.assertNotIn("dog_bite", ruled_out)

    def test_cold_check_only_considers_cold_injuries(self):
        self.start(category="cold")
        self.answer_danger("no")  # cold has no photo step, so this starts the questions
        ruled_out = self.client.session["check"]["start_with"]["ruled_out"]
        self.assertIn("dog_bite", ruled_out)
        self.assertNotIn("chilblains", ruled_out)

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


PASSED_BURN_DANGER = ["burn_electric", "burn_chemical"]
CUT_GIVEN = {"cut_q": "yes"}  # why: the app fills this in for the "Cut" category (categories.csv given)


class ReasonsTests(SimpleTestCase):
    """The "why we said this" lines on the result page."""

    def test_only_warning_signs_that_counted_are_listed(self):
        check = engine.start(category="burned")
        engine.answer(check, "sun", "no")  # not a warning sign
        engine.answer(check, "burn_big", "yes")
        engine.answer(check, "blisters", "not_sure")  # worth 1 point, so a doubt adds nothing and isn't listed
        engine.answer(check, "burn_place", "not_sure")  # hospital-level: a doubt counts in full
        texts = engine.reasons(check)
        self.assertEqual([unsure for _, unsure in texts], [False, True])
        self.assertIn("palm", texts[0][0])

    def test_no_why_lines_under_home_care(self):
        check = engine.start(category="burned", ruled_out=PASSED_BURN_DANGER)
        engine.answer(check, "sun", "no")
        engine.answer(check, "blisters", "yes")  # 1 point: not enough to leave home care
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "no")
        found = engine.result(check)
        self.assertEqual(found.urgency, "home")
        self.assertEqual(found.reasons, [])

    def test_child_line_only_when_age_raised_the_urgency(self):
        def finished(child: bool) -> engine.Result:
            check = engine.start(known_injury="burn_blister", child=child)
            while (question := engine.next_question(check)) is not None:
                engine.answer(check, question.id, "yes" if question.id == "blisters" else "no")
            return engine.result(check)

        self.assertTrue(finished(child=True).child_careful)
        self.assertFalse(finished(child=False).child_careful)

    def test_no_child_line_when_an_adult_gets_the_same_advice(self):
        # why: warning signs not asked yet raise everyone to doctor_today, so age changed nothing
        found = engine.result(engine.start(known_injury="burn_blister", child=True))
        self.assertEqual(found.urgency, "doctor_today")
        self.assertFalse(found.child_careful)


class BurnTests(SimpleTestCase):
    """Real burn situations should get the advice NHS gives."""

    def run_burn(self, yes: set[str], child: bool = False) -> engine.Result:
        # why: in the app the danger step always comes first; "no" to electricity and chemicals rules those out
        check = engine.start(category="burned", child=child, ruled_out=PASSED_BURN_DANGER)
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "yes" if question.id in yes else "no")
        return engine.result(check)

    def test_small_red_burn_is_home_care(self):
        found = self.run_burn(yes=set())
        self.assertEqual((found.best.id, found.urgency), ("burn_small", "home"))

    def test_small_blister_burn_is_home_for_adult_doctor_for_child(self):
        self.assertEqual(self.run_burn(yes={"blisters"}).urgency, "home")
        self.assertEqual(self.run_burn(yes={"blisters"}, child=True).urgency, "doctor_today")

    def test_big_burn_is_hospital_and_says_why(self):
        found = self.run_burn(yes={"burn_big"})
        self.assertEqual(found.urgency, "hospital_now")
        self.assertTrue(any("palm" in text for text, _ in found.reasons))

    def test_deep_or_face_burn_is_hospital(self):
        self.assertEqual(self.run_burn(yes={"burn_deep"}).urgency, "hospital_now")
        self.assertEqual(self.run_burn(yes={"burn_place"}).urgency, "hospital_now")

    def test_sunburn_is_not_sent_to_hospital_for_being_big(self):
        found = self.run_burn(yes={"sun"})
        self.assertEqual((found.best.id, found.urgency), ("sunburn", "home"))

    def test_bad_sunburn_needs_a_doctor(self):
        self.assertEqual(self.run_burn(yes={"sun", "sun_bad"}).urgency, "doctor_today")

    def test_danger_no_rules_the_injury_out(self):
        check = engine.start(category="burned", ruled_out=["burn_electric"])
        self.assertLess(check.scores["burn_electric"], check.scores["burn_small"] / 50)

    def test_not_sure_about_the_sun_still_asks_size_and_place(self):
        check = engine.start(category="burned", ruled_out=PASSED_BURN_DANGER)
        asked = []
        while (question := engine.next_question(check)) is not None:
            asked.append(question.id)
            engine.answer(check, question.id, "not_sure" if question.id == "sun" else "no")
        self.assertIn("burn_big", asked)
        self.assertIn("burn_place", asked)

    def test_skipping_before_the_sun_question_is_never_home_care(self):
        check = engine.start(category="burned", ruled_out=PASSED_BURN_DANGER)
        engine.answer(check, "burn_deep", "no")
        engine.answer(check, "blisters", "no")
        self.assertNotEqual(engine.result(check).urgency, "home")

    def test_sun_is_asked_before_the_questions_that_depend_on_it_would_be_skipped(self):
        check = engine.start(category="burned", ruled_out=PASSED_BURN_DANGER)
        engine.answer(check, "burn_deep", "no")
        engine.answer(check, "blisters", "no")
        self.assertEqual(engine.next_question(check).id, "sun")


class WordingTests(SimpleTestCase):
    """{they} / {their} placeholders become "you" / "your" when the user is the one who's hurt."""

    def test_you_and_they_forms(self):
        from triage.wording import person

        text = "{They} should sit up. Is {their} arm hurt? Keep {them} warm, {themselves} too."
        self.assertEqual(person(text, you=True), "You should sit up. Is your arm hurt? Keep you warm, yourself too.")
        self.assertEqual(person(text, you=False), "They should sit up. Is their arm hurt? Keep them warm, themselves too.")

    def test_typo_in_a_placeholder_is_caught(self):
        from triage.wording import check_placeholders

        with self.assertRaises(ValueError):
            check_placeholders("Is {thier} arm hurt?", "test")
        with self.assertRaises(ValueError):
            check_placeholders("Is {their arm hurt?", "test")


class PersonFlowTests(TestCase):
    def danger_page(self, who: str) -> str:
        self.client.post(reverse("triage:who"), {"who": who})
        self.client.post(reverse("triage:what"), {"category": "burned"})
        return self.client.get(reverse("triage:danger")).content.decode()

    def test_me_gets_you(self):
        page = self.danger_page("me")
        self.assertIn("Is it hard for you to breathe?", page)
        self.assertNotIn("{", page.split("<body")[1])

    def test_someone_else_gets_they(self):
        self.assertIn("Is it hard for them to breathe?", self.danger_page("someone"))


class AdviceTests(TestCase):
    def test_every_burn_result_has_steps_and_a_source(self):
        from triage import content

        for injury in engine.load_content().injuries.values():
            if "burned" in injury.categories:
                advice = content.advice().get(injury.advice_group)
                self.assertIsNotNone(advice, injury.id)
                self.assertTrue(advice.do and advice.source.startswith("https://"), injury.id)

    def test_injury_page_shows_the_steps(self):
        page = self.client.get(reverse("triage:injury_page", args=["burn_small"]))
        self.assertContains(page, "cool running water for 20 minutes")

    def test_hospital_heading_never_shows_home_care_steps(self):
        # why: "not sure" about the face adds hospital-level points but doesn't change the likeliest injury
        check = engine.start(category="burned", ruled_out=PASSED_BURN_DANGER)
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "not_sure" if question.id == "burn_place" else "no")
        found = engine.result(check)
        self.assertEqual(found.urgency, "hospital_now")
        self.assertEqual(found.best.id, "burn_small")
        self.assertTrue(found.raised)


class CutTests(SimpleTestCase):
    """Real cut situations should get the advice NHS gives."""

    def run_cut(self, yes: set[str], child: bool = False) -> engine.Result:
        check = engine.start(category="cut", child=child, ruled_out=["object_stuck"], given=CUT_GIVEN)
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "yes" if question.id in yes else "no")
        return engine.result(check)

    def test_small_clean_cut_is_home_care(self):
        found = self.run_cut(yes=set())
        self.assertEqual((found.best.id, found.urgency), ("cut_small", "home"))

    def test_scrape_is_home_care(self):
        # why: a scrape and a small cut get the same advice, so the engine needn't tell them apart
        found = self.run_cut(yes={"scrape_q"})
        self.assertEqual((found.best.advice_group, found.urgency), ("wound_clean_cover", "home"))

    def test_gaping_cut_needs_a_doctor_today(self):
        found = self.run_cut(yes={"big_cut"})
        self.assertEqual((found.best.id, found.urgency), ("cut_deep", "doctor_today"))

    def test_deep_face_palm_or_numb_is_hospital(self):
        for sign in ("deep_or_face", "numb"):
            found = self.run_cut(yes={sign})
            self.assertEqual(found.urgency, "hospital_now", sign)
            self.assertTrue(found.raised or found.best.urgency == "hospital_now", sign)

    def test_not_sure_if_infected_still_asks_about_fever(self):
        check = engine.start(category="cut", ruled_out=["object_stuck"], given=CUT_GIVEN)
        asked = []
        while (question := engine.next_question(check)) is not None:
            asked.append(question.id)
            engine.answer(check, question.id, "not_sure" if question.id == "infected" else "no")
        self.assertIn("infected_sick", asked)

    def test_doctor_heading_shows_doctor_steps(self):
        found = self.run_cut(yes={"big_cut"})
        self.assertEqual(found.urgency, "doctor_today")
        self.assertEqual(found.best.id, "cut_deep")

    def test_wound_still_dirty_after_washing_needs_a_doctor(self):
        self.assertEqual(self.run_cut(yes={"dirty"}).urgency, "doctor_today")

    def test_nail_poke_needs_a_doctor(self):
        found = self.run_cut(yes={"poke"})
        self.assertEqual((found.best.id, found.urgency), ("puncture", "doctor_today"))

    def test_splinter_is_home_care(self):
        found = self.run_cut(yes={"splinter_q"})
        self.assertEqual((found.best.id, found.urgency), ("splinter", "home"))

    def test_infected_wound_with_fever_is_hospital_with_infection_steps(self):
        found = self.run_cut(yes={"infected", "infected_sick"})
        self.assertEqual(found.urgency, "hospital_now")
        self.assertEqual(found.best.id, "infection_spreading")


class FallHitTests(SimpleTestCase):
    """Falls and hits: one "where does it hurt?" tap, then a few questions."""

    def visit(self, category: str, where: str, yes: set[str], child: bool = False) -> engine.Result:
        from triage import content

        given = dict(content.places()[where].given)
        check = engine.start(category=category, child=child, ruled_out=["head_serious", "object_stuck"], given=given)
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "yes" if question.id in yes else "no")
        return engine.result(check)

    def test_twisted_ankle_is_home_care(self):
        self.assertEqual(self.visit("fell", "leg", {"twisted"}).best.id, "sprain")
        self.assertEqual(self.visit("fell", "leg", {"twisted"}).urgency, "home")

    def test_cannot_stand_on_it_needs_a_doctor(self):
        self.assertEqual(self.visit("fell", "leg", {"bad_limb"}).urgency, "doctor_today")

    def test_crack_or_numb_limb_is_hospital(self):
        self.assertEqual(self.visit("fell", "leg", {"crack"}).urgency, "hospital_now")

    def test_a_cut_after_a_fall_is_always_checked(self):
        # why: a fall can cause two injuries; a gaping cut must count even when the best match is a sprain or head bump
        self.assertEqual(self.visit("fell", "leg", {"cut_q", "big_cut"}).urgency, "doctor_today")
        self.assertEqual(self.visit("fell", "head", {"cut_q", "deep_or_face"}).urgency, "hospital_now")
        self.assertEqual(self.visit("hit", "eye", {"cut_q", "deep_or_face"}).urgency, "hospital_now")

    def test_child_head_bump_with_a_cut_still_sees_a_doctor(self):
        self.assertEqual(self.visit("fell", "head", {"cut_q"}, child=True).urgency, "doctor_today")

    def test_head_warning_signs(self):
        self.assertEqual(self.visit("fell", "head", {"head_signs"}).urgency, "hospital_now")
        self.assertEqual(self.visit("fell", "head", {"drunk_dizzy"}).urgency, "doctor_today")

    def test_knock_to_the_nose_without_blood_is_not_a_cut(self):
        self.assertEqual(self.visit("hit", "nose", set()).best.id, "face_knock")
        self.assertEqual(self.visit("hit", "mouth", set()).best.id, "face_knock")

    def test_cut_box_matches_how_bad_the_cut_is(self):
        from triage.views import cut_advice
        for place, yes, group_first_step in [
            ("head", {"cut_q"}, "wound_clean_cover"),
            ("head", {"cut_q", "big_cut"}, "wound_stitches"),
            ("eye", {"cut_q", "deep_or_face"}, "wound_hospital"),
        ]:
            check = engine.start(category="fell", given=dict(content.places()[place].given))
            while (question := engine.next_question(check)) is not None:
                engine.answer(check, question.id, "yes" if question.id in yes else "no")
            box = cut_advice(check, engine.result(check))
            self.assertEqual(box, content.advice()[group_first_step], (place, yes))

    def test_hurt_ankle_still_asks_about_the_head(self):
        found = self.visit("fell", "leg", {"head_hit", "big_knock"})
        self.assertEqual(found.urgency, "hospital_now")

    def test_head_bump_is_home_for_adult_doctor_for_child(self):
        self.assertEqual(self.visit("fell", "head", set()).urgency, "home")
        self.assertEqual(self.visit("fell", "head", set(), child=True).urgency, "doctor_today")

    def test_big_knock_to_the_head_is_hospital(self):
        self.assertEqual(self.visit("fell", "head", {"big_knock"}).urgency, "hospital_now")

    def test_black_eye_and_eye_warning_signs(self):
        self.assertEqual(self.visit("hit", "eye", set()).best.id, "black_eye")
        self.assertEqual(self.visit("hit", "eye", {"eye_bad"}).urgency, "hospital_now")

    def test_knocked_out_tooth_is_urgent(self):
        found = self.visit("hit", "mouth", {"tooth_q", "tooth_out_q"})
        self.assertEqual((found.best.id, found.urgency), ("tooth_out", "hospital_now"))

    def test_scraped_knee_from_a_fall_is_home_care(self):
        # why: a scrape must not come out as "sprain" just because the cut rows were blank for limb questions
        found = self.visit("fell", "leg", {"cut_q", "scrape_q"})
        self.assertEqual((found.best.advice_group, found.urgency), ("wound_clean_cover", "home"))

    def test_scraped_knee_and_hit_head_still_counts_the_head(self):
        found = self.visit("fell", "leg", {"cut_q", "head_hit"})
        self.assertIn("head_bump", {found.best.id} | {i.id for i in found.also})

    def test_unsure_about_a_doctor_level_sign_alone_stays_home(self):
        check = engine.start(category="fell", given=dict(content.places()["leg"].given))
        while (question := engine.next_question(check)) is not None:
            engine.answer(check, question.id, "not_sure" if question.id == "dirty" else "yes" if question.id == "cut_q" else "no")
        self.assertEqual(engine.result(check).urgency, "home")

    def test_unsure_doctor_level_sign_is_shown_on_the_result(self):
        check = engine.start(category="fell", given=dict(content.places()["leg"].given))
        engine.answer(check, "cut_q", "yes")
        engine.answer(check, "dirty", "not_sure")
        engine.answer(check, "deep_or_face", "not_sure")  # hospital-level: counted in full, so not listed
        self.assertEqual([q.id for q in engine.unsure_signs(check)], ["dirty"])

    def test_unsure_one_point_signs_are_not_listed(self):
        check = engine.start(category="burned")
        engine.answer(check, "blisters", "not_sure")
        self.assertEqual(engine.unsure_signs(check), [])

    def test_unsure_about_a_hospital_level_sign_still_counts_in_full(self):
        check = engine.start(category="cut", given={"cut_q": "yes"})
        engine.answer(check, "deep_or_face", "not_sure")
        self.assertEqual(engine.urgency_from_points(check.points), "hospital_now")

    def test_knock_somewhere_else_needs_a_doctor(self):
        found = self.visit("fell", "body", set())
        self.assertEqual((found.best.id, found.urgency), ("body_knock", "doctor_today"))


class WhereScreenTests(TestCase):
    def test_fall_goes_through_where_screen(self):
        self.client.post(reverse("triage:who"), {"who": "me"})
        self.client.post(reverse("triage:what"), {"category": "fell"})
        page = self.client.get(reverse("triage:danger"))
        response = self.client.post(reverse("triage:danger"), dict.fromkeys([c.id for c in page.context["checks"]], "no"))
        self.assertRedirects(response, reverse("triage:where"))
        self.client.post(reverse("triage:where"), {"place": "leg"})
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        given = self.client.session["check"]["start_with"]["given"]
        self.assertEqual(given["limb"], "yes")
        self.assertEqual(self.client.get(reverse("triage:question")).context["question"].id, "crack")


    def test_result_page_shows_cut_steps_next_to_a_sprain(self):
        self.client.post(reverse("triage:who"), {"who": "me"})
        self.client.post(reverse("triage:what"), {"category": "fell"})
        page = self.client.get(reverse("triage:danger"))
        self.client.post(reverse("triage:danger"), dict.fromkeys([c.id for c in page.context["checks"]], "no"))
        self.client.post(reverse("triage:where"), {"place": "leg"})
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        for _ in range(20):
            page = self.client.get(reverse("triage:question"))
            if page.status_code == 302:
                break
            qid = page.context["question"].id
            self.client.post(reverse("triage:question"), {"question": qid, "reply": "yes" if qid in ("cut_q", "twisted") else "no"})
        page = self.client.get(reverse("triage:result"))
        self.assertContains(page, "For the cut or scrape")


class ReadAloudTests(TestCase):
    """The 'listen to these steps' audio. Polly is replaced by a fake, so tests never call AWS."""

    def read(self, group: str, fake_speak):
        with patch("triage.speech.speak", fake_speak):
            return self.client.get(reverse("triage:read_aloud", args=[group]))

    def test_returns_audio_of_our_own_steps(self):
        fake = MagicMock(return_value=b"mp3-bytes")
        reply = self.read("burn_hospital", fake)  # why: its steps contain {They}, so the placeholder check means something
        self.assertEqual(reply["Content-Type"], "audio/mpeg")
        self.assertEqual(reply.content, b"mp3-bytes")
        text = fake.call_args.args[0]
        self.assertTrue(text.startswith("Step 1. "))
        self.assertNotIn("{", text)  # placeholders filled in, never read out as "brace their brace"

    def test_wording_follows_who_is_hurt(self):
        fake = MagicMock(return_value=b"mp3")
        self.client.post(reverse("triage:who"), {"who": "me"})
        self.read("burn_hospital", fake)
        self.assertIn("You shouldn't drive", fake.call_args.args[0])
        self.client.post(reverse("triage:who"), {"who": "someone"})
        self.read("burn_hospital", fake)
        self.assertIn("They shouldn't drive", fake.call_args.args[0])

    def test_unknown_group_is_not_found(self):
        self.assertEqual(self.read("no_such_group", MagicMock()).status_code, 404)

    def test_polly_failure_is_a_clear_error_not_a_crash(self):
        broken = MagicMock(side_effect=ClientError({"Error": {"Code": "Throttling", "Message": "slow down"}}, "SynthesizeSpeech"))
        with self.assertLogs("triage.views", level="ERROR"):
            reply = self.read("burn_cool_cover", broken)
        self.assertEqual(reply.status_code, 503)

    def test_injury_page_has_the_player(self):
        injury = next(i for i in engine.load_content().injuries.values() if i.advice_group == "burn_cool_cover")
        page = self.client.get(reverse("triage:injury_page", args=[injury.id]))
        self.assertContains(page, reverse("triage:read_aloud", args=["burn_cool_cover"]))


class SpeechTextTests(SimpleTestCase):
    def test_steps_are_numbered_then_donts(self):
        self.assertEqual(speech.steps_text(("Cool it.", "Cover it."), ("No ice.",)), "Step 1. Cool it. Step 2. Cover it. Don't: No ice.")

    def test_empty_or_huge_text_is_refused_before_calling_aws(self):
        with patch("triage.speech.polly") as polly:
            with self.assertRaises(ValueError):
                speech.speak.__wrapped__("   ")
            with self.assertRaises(ValueError):
                speech.speak.__wrapped__("x" * (speech.MAX_CHARACTERS + 1))
            polly.assert_not_called()


class StoryTests(TestCase):
    """The 'tell us in your own words' box, with Bedrock replaced by a fixed reply."""

    def tell(self, reply: str, story: str = "something happened"):
        self.client.post(reverse("triage:who"), {"who": "me"})
        with patch("triage.understand.ask_model", return_value=reply):
            return self.client.post(reverse("triage:what"), {"story": story})

    def test_story_picks_the_category_and_ticks_named_dangers(self):
        response = self.tell('{"category": "bitten", "danger": ["swelling"], "bite": "bee_sting", "answers": {}}')
        self.assertRedirects(response, reverse("triage:danger"))
        page = self.client.get(reverse("triage:danger"))
        self.assertContains(page, 'name="swelling" value="yes" required checked')
        self.assertNotContains(page, 'name="snake" value="yes" required checked')
        self.assertContains(page, "Bee or wasp sting")  # what we understood, so they can check it

    def test_named_bite_skips_the_picker(self):
        self.tell('```json\n{"category": "cut", "danger": [], "bite": "dog_bite", "answers": {}}\n```')
        page = self.client.get(reverse("triage:danger"))
        ids = [check.id for check in page.context["checks"]]
        self.client.post(reverse("triage:danger"), dict.fromkeys(ids, "no"))
        self.assertEqual(self.client.get(reverse("triage:question")).context["question"].id, "bite_deep")

    def test_aws_error_asks_them_to_tap_instead(self):
        self.client.post(reverse("triage:who"), {"who": "me"})
        error = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse")
        with patch("triage.understand.ask_model", side_effect=error):
            page = self.client.post(reverse("triage:what"), {"story": "I fell"})
        self.assertContains(page, "couldn't read that")

    def test_refusal_text_asks_them_to_tap_instead(self):
        self.assertContains(self.tell("Sorry, I can't help with that."), "couldn't read that")

    def test_no_category_asks_them_to_pick(self):
        self.assertContains(self.tell('{"category": null, "danger": [], "bite": null, "answers": {}}'), "couldn't tell")


class UnderstandRulesTests(TestCase):
    def test_only_more_careful(self):
        found = understand.checked(
            '{"category": "cut", "danger": ["bleeding", "made_up"], "bite": null,'
            ' "answers": {"big_cut": "no", "deep_or_face": "yes", "scrape_q": "no", "nope": "yes", "dirty": "maybe"}}'
        )
        self.assertEqual(found.danger, ["bleeding"])  # unknown ids are dropped
        # a warning sign is never counted from their words, only asked first; plain questions may be "no"
        self.assertEqual(found.answers, {"scrape_q": "no"})
        self.assertEqual(found.ask_first, ["deep_or_face"])

    def test_drops_answers_from_another_category(self):
        found = understand.checked('{"category": "bitten", "bite": "dog_bite", "answers": {"deep_or_face": "yes", "bite_deep": "yes"}}')
        self.assertEqual((found.answers, found.ask_first), ({}, ["bite_deep"]))

    def test_gate_answers_that_hide_signs_must_be_tapped(self):
        # why: "sun": "yes" would hide the big-burn and face-burn warning signs
        found = understand.checked('{"category": "burned", "answers": {"sun": "yes", "blisters": "yes", "burn_deep": "yes"}}')
        # sun=yes would hide the big-burn and face-burn signs, so it's still asked; blisters and burn_deep are
        # warning signs, so they're asked first, not counted
        self.assertEqual((found.answers, found.ask_first), ({}, ["blisters", "burn_deep"]))

    def test_a_gate_answer_that_only_opens_signs_is_taken(self):
        # "the silencer touched my leg": not the sun, which opens the big-burn and face-burn questions
        found = understand.checked('{"category": "burned", "answers": {"sun": "no"}}')
        self.assertEqual(found.answers, {"sun": "no"})
        found = understand.checked('{"category": "cut", "answers": {"cut_q": "yes"}}')
        self.assertEqual(found.answers, {"cut_q": "yes"})
        found = understand.checked('{"category": "cut", "answers": {"cut_q": "no"}}')
        self.assertEqual(found.answers, {})  # "no" would hide the cut warning signs

    def test_odd_shapes_are_unreadable_not_a_crash(self):
        for reply in ('{"category": ["cut"]}', '{"category": "cut", "danger": 5}', '{"category": "cut", "danger": [{}]}'):
            with self.assertRaises(ValueError):
                understand.checked(reply)

    def test_reads_where_it_hurts(self):
        self.assertEqual(understand.checked('{"category": "fell", "place": "leg"}').place, "leg")
        # why: "other" (somewhere else) and made-up places are ignored, so the where screen is still asked
        self.assertIsNone(understand.checked('{"category": "fell", "place": "other"}').place)
        self.assertIsNone(understand.checked('{"category": "fell", "place": "knee"}').place)

    def test_knee_in_their_words_skips_the_where_screen(self):
        reply = '{"category": "fell", "danger": [], "bite": null, "place": "leg", "answers": {}}'
        with patch("triage.understand.ask_model", return_value=reply):
            self.client.post(reverse("triage:who"), {"who": "me"})
            self.client.post(reverse("triage:what"), {"story": "fell off my cycle, hurt my knee"})
        page = self.client.get(reverse("triage:danger"))
        self.assertContains(page, "leg, knee, ankle or foot")
        response = self.client.post(reverse("triage:danger"), dict.fromkeys([c.id for c in page.context["checks"]], "no"))
        self.assertRedirects(response, reverse("triage:photo"))

    def test_place_from_their_words_never_closes_a_gate(self):
        # why: "scraped knee, nose bleeding a lot" must still ask the nosebleed warning sign
        reply = '{"category": "fell", "danger": [], "bite": null, "place": "leg", "answers": {}}'
        with patch("triage.understand.ask_model", return_value=reply):
            self.client.post(reverse("triage:who"), {"who": "me"})
            self.client.post(reverse("triage:what"), {"story": "fell off bike, scraped knee, nose bleeding a lot"})
        page = self.client.get(reverse("triage:danger"))
        self.client.post(reverse("triage:danger"), dict.fromkeys([c.id for c in page.context["checks"]], "no"))
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        self.assertEqual(self.client.session["check"]["start_with"]["given"], {"limb": "yes"})

    def test_a_tapped_place_is_asked_again_after_going_back(self):
        self.client.post(reverse("triage:who"), {"who": "me"})
        self.client.post(reverse("triage:what"), {"category": "fell"})
        page = self.client.get(reverse("triage:danger"))
        no_danger = dict.fromkeys([c.id for c in page.context["checks"]], "no")
        self.client.post(reverse("triage:danger"), no_danger)
        self.client.post(reverse("triage:where"), {"place": "leg"})
        self.assertRedirects(self.client.post(reverse("triage:danger"), no_danger), reverse("triage:where"))

    def test_a_warning_sign_from_their_words_is_asked_first_not_counted(self):
        reply = '{"category": "fell", "danger": [], "place": "arm", "answers": {"deep_or_face": "yes"}}'
        with patch("triage.understand.ask_model", return_value=reply):
            self.client.post(reverse("triage:who"), {"who": "me"})
            self.client.post(reverse("triage:what"), {"story": "hurt my elbow cycling, hurts a lot"})
        page = self.client.get(reverse("triage:danger"))
        self.client.post(reverse("triage:danger"), dict.fromkeys([c.id for c in page.context["checks"]], "no"))
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        self.assertEqual(self.client.session["check"]["points"], 0)
        self.assertEqual(self.client.get(reverse("triage:question")).context["question"].id, "deep_or_face")

    def test_rejects_long_text_without_calling_aws(self):
        with patch("triage.understand.ask_model") as ask:
            with self.assertRaises(ValueError):
                understand.understand("x" * (understand.MAX_TEXT + 1))
            ask.assert_not_called()


class SlipAndTimerTests(TestCase):
    def burn_check(self, who: str = "child") -> None:
        """Run a burn check up to its first question, then answer it."""
        self.client.post(reverse("triage:who"), {"who": who})
        self.client.post(reverse("triage:what"), {"category": "burned"})
        checks = self.client.get(reverse("triage:danger")).context["checks"]
        self.client.post(reverse("triage:danger"), {c.id: "no" for c in checks})
        self.client.post(reverse("triage:photo"), {"skip": "1"})
        first = self.client.get(reverse("triage:question")).context["question"]
        self.client.post(reverse("triage:question"), {"question": first.id, "reply": "no"})

    def test_slip_needs_a_check(self):
        self.assertRedirects(self.client.get(reverse("triage:slip")), reverse("triage:who"))

    def test_slip_shows_answers_and_a_whatsapp_link(self):
        self.burn_check()
        page = self.client.get(reverse("triage:slip"))
        html = page.content.decode()
        self.assertEqual(page.status_code, 200)
        self.assertIn("A child", html)
        self.assertIn("Burned or scalded", html)
        self.assertEqual(len(page.context["answers"]), 1)
        self.assertTrue(page.context["whatsapp"].startswith("https://wa.me/?text="))
        self.assertNotIn("{", html.split("<body")[1])

    def test_every_timer_matches_a_time_in_its_own_steps(self):
        from triage import content

        for group, timer in content.timers().items():
            steps = " ".join(content.advice()[group].do)
            self.assertIn(f"{timer.minutes} minutes", steps, group)

    def test_burn_page_has_a_timer(self):
        page = self.client.get(reverse("triage:injury_page", args=["burn_small"]))
        self.assertContains(page, "Start a 20-minute timer")


class MythTests(TestCase):
    def test_every_myth_loads_with_a_source(self):
        myths = content.myths()
        self.assertGreaterEqual(len(myths), 30)
        self.assertTrue(all(m.source.startswith("https://") and m.explain for m in myths))

    def test_myths_page_lists_them(self):
        page = self.client.get(reverse("triage:myths"))
        self.assertContains(page, "Myth or fact?")
        self.assertContains(page, "Tip your head back to stop a nosebleed")


class PrepareTests(TestCase):
    def test_prepare_page_lists_the_kit_with_sources(self):
        page = self.client.get(reverse("triage:prepare"))
        self.assertContains(page, "1800 116 117")
        self.assertEqual(len(page.context["kit"]) + len(page.context["medicines"]), len(content.kit()))
        self.assertTrue(all(item.source.startswith("https://") for item in content.kit()))


class BodyPartTests(TestCase):
    """A part named in their words ("my left ankle") shows up in the questions and the result."""

    def test_part_fills_the_slot_and_falls_back_without_one(self):
        from triage.wording import Speaker, person
        text = "Is {part|it} swollen? {Part|It} hurts."
        self.assertEqual(person(text, Speaker(True, "ankle")), "Is your ankle swollen? Your ankle hurts.")
        self.assertEqual(person(text, Speaker(False, "knee")), "Is their knee swollen? Their knee hurts.")
        self.assertEqual(person(text, False), "Is it swollen? It hurts.")
        self.assertEqual(person(text, Speaker(True, "made up")), "Is it swollen? It hurts.")

    def test_reads_part_and_side_and_drops_a_mismatch(self):
        found = understand.checked('{"category": "fell", "place": "leg", "part": "ankle", "side": "left", "answers": {}}')
        self.assertEqual((found.place, found.part, found.side), ("leg", "ankle", "left"))
        found = understand.checked('{"category": "fell", "place": "arm", "part": "knee", "side": "up", "answers": {}}')
        self.assertEqual((found.place, found.part, found.side), ("arm", "", ""))
        found = understand.checked('{"category": "fell", "place": null, "part": "wrist", "answers": {}}')
        self.assertEqual((found.place, found.part), ("arm", "wrist"))  # the part tells the place

    def start_story(self, reply: str, who: str = "someone") -> None:
        with patch("triage.understand.ask_model", return_value=reply):
            self.client.post(reverse("triage:who"), {"who": who})
            self.client.post(reverse("triage:what"), {"story": "jumped in badminton and twisted my left ankle"})
        page = self.client.get(reverse("triage:danger"))
        self.assertContains(page, "Fell, left ankle")
        self.client.post(reverse("triage:danger"), dict.fromkeys([c.id for c in page.context["checks"]], "no"))
        self.client.post(reverse("triage:photo"), {"skip": "1"})

    def test_questions_and_result_name_their_part(self):
        self.start_story('{"category": "fell", "place": "leg", "part": "ankle", "side": "left", "answers": {"twisted": "yes"}}')
        texts = []
        for _ in range(12):
            page = self.client.get(reverse("triage:question"))
            question = (page.context or {}).get("question")
            if question is None:
                break
            texts.append(page.content.decode())
            self.client.post(reverse("triage:question"), {"question": question.id, "reply": "no"})
        self.assertTrue(any("their ankle, or any other arm or leg, now blue" in t for t in texts))
        self.assertTrue(all("the arm or leg" not in t for t in texts))
        self.assertContains(self.client.get(reverse("triage:result")), "Most likely, for their left ankle")

    def test_warning_signs_add_the_part_and_keep_every_limb(self):
        # why: "scraped my knee" + a bent wrist: the bent-bone check must still ask about any arm or leg
        from triage.wording import Speaker, person
        bone = next(c.text for c in content.danger_checks() if c.id == "bone")
        self.assertIn("your knee, or any other arm or leg", person(bone, Speaker(True, "knee")))
        crack = engine.load_content().questions["crack"].text
        self.assertIn("their ankle, or any other arm or leg", person(crack, Speaker(False, "ankle")))

    def test_guide_pages_never_name_the_part(self):
        self.start_story('{"category": "fell", "place": "leg", "part": "ankle", "side": "left", "answers": {}}')
        page = self.client.get(reverse("triage:injury_page", args=["sprain"])).content.decode()
        self.assertIn("Rest it,", page)
        main = page.split("<main")[1] if "<main" in page else page
        # why: the guide's own sourced text may say "ankles"; what must never appear is the person's own part
        self.assertNotIn("your ankle", main)
        self.assertNotIn("left ankle", main)
        self.assertNotIn("their ankle", main)

    def test_every_part_sentence_has_hand_written_hindi(self):
        from triage import hindi, hindi_parts
        from triage.wording import PARTS, Speaker, person
        made = hindi_parts.translations(dict(hindi.catalog()))
        self.assertGreaterEqual(len(hindi_parts.texts_with_a_part()), 8)  # crack, bone, twisted, patch, rest, raise...
        for text in hindi_parts.texts_with_a_part():
            for part in PARTS:
                for you in (True, False):
                    self.assertIn(person(text, Speaker(you, part)), made)

    def test_tapping_another_place_replaces_the_part(self):
        # why: they typed "ankle" but tapped Arm: the ankle was wrong, and the tap still tells us it's an arm
        self.start_story('{"category": "fell", "place": "leg", "part": "ankle", "side": "left", "answers": {}}')
        self.client.post(reverse("triage:where"), {"place": "arm"})
        self.assertEqual(self.client.session["flow"]["part"], "arm")
        self.assertEqual(self.client.session["flow"]["side"], "")


class ResultCardTests(TestCase):
    """The "what it is" card on the result page."""

    def result_for(self, injury: str, given: dict | None = None, points: int = 0) -> str:
        from dataclasses import asdict
        self.client.post(reverse("triage:who"), {"who": "me"})
        check = engine.start(known_injury=injury, given=given)
        check.points = points
        from django.conf import settings
        session = self.client.session
        session["check"] = asdict(check)
        session.save()
        # why: signed-cookie sessions live in the cookie itself, so the saved session has to be put back in it
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        return self.client.get(reverse("triage:result")).content.decode()

    def test_a_note_without_an_about_card_still_shows(self):
        # why: wound_infected has no about.csv row; its "go to a hospital if..." note must not vanish
        page = self.result_for("wound_infected")
        self.assertIn("Go to a hospital straight away if you get a very high temperature", page)

    def test_raised_advice_hides_the_reassuring_description(self):
        page = self.result_for("insect_bite", points=6)
        self.assertIn("Go to a hospital now", page)
        self.assertNotIn("Most are harmless", page)
        self.assertNotIn("about-photo", page)


class HindiTests(TestCase):
    def test_walk_skips_scripts_and_no_translate_parts(self):
        from triage import hindi
        page = '<p>Hold it</p><script>var a = "Hidden text";</script><b translate="no">Patti app</b><input placeholder="Type here">'
        self.assertEqual(hindi.texts_in(page), ["Hold it", "Type here"])

    def test_translate_page_uses_the_catalog_and_keeps_unknown_text(self):
        from unittest import mock
        from triage import hindi
        page = '<html lang="en"><p> Yes </p><p>Unknown words</p></html>'
        with mock.patch.object(hindi, "catalog", return_value={"Yes": "हाँ"}):
            self.assertEqual(hindi.translate_page(page), '<html lang="hi"><p> हाँ </p><p>Unknown words</p></html>')

    def test_language_button_sets_cookie_and_only_redirects_on_site(self):
        response = self.client.post(reverse("triage:set_language"), {"lang": "hi", "next": "https://evil.example/"})
        self.assertEqual(response["Location"], "/")
        self.assertEqual(response.cookies["lang"].value, "hi")
        response = self.client.post(reverse("triage:set_language"), {"lang": "en", "next": "/prepare/"})
        self.assertEqual(response["Location"], "/prepare/")

    def test_every_page_text_has_a_hindi_translation(self):
        from unittest import mock
        from triage import hindi
        from triage.management.commands import build_hindi
        # why: the same pages build_hindi walks, so a new or changed text is caught here first
        texts = {text for page in build_hindi.Command().pages() for text in hindi.texts_in(page)}
        missing = sorted(texts - hindi.catalog().keys())
        self.assertEqual(missing, [], "run: python manage.py build_hindi")

    def test_attributes_swap_only_their_own_value_and_respect_translate_no(self):
        from unittest import mock
        from triage import hindi
        page = '<input value="Search" placeholder="Search"><input translate="no" placeholder="Name here"><!-- <p>Old text</p> --><p>&nbsp;</p>'
        self.assertEqual(hindi.texts_in(page), ["Search"])
        with mock.patch.object(hindi, "catalog", return_value={"Search": "खोजें"}):
            self.assertIn('value="Search" placeholder="खोजें"', hindi.translate_page(page))


class GuessGameTests(TestCase):
    def test_every_question_splits_the_cards_and_never_says_both(self):
        from triage import games
        data = engine.load_content()
        for ask in games.category_asks(data) + games.question_asks(data):
            self.assertTrue(ask.yes and ask.no, ask.id)
            self.assertFalse(set(ask.yes) & set(ask.no), ask.id)

    def test_a_follow_up_question_only_answers_for_injuries_it_would_be_asked_about(self):
        from triage import games
        data = engine.load_content()
        for ask in games.question_asks(data):
            question = data.questions[ask.id]
            for injury_id in (*ask.yes, *ask.no):
                self.assertTrue(games.gate_open(data, injury_id, question), (ask.id, injury_id))

    def test_guess_page_has_cards_questions_and_secrets(self):
        page = self.client.get(reverse("triage:guess"))
        self.assertContains(page, "data-card=")
        self.assertContains(page, "data-ask=")
        secrets = page.context["secrets"].split()
        cards = {entry["injury"].id for entry in page.context["cards"]}
        self.assertGreaterEqual(len(secrets), 20)
        self.assertTrue(set(secrets) <= cards)


class SourcesAndPhotosTests(TestCase):
    def test_every_source_listed_is_really_used(self):
        # why: the data page lists every source; one that backs no line would be a false citation
        used = {line.source.key for advice in content.advice().values() for line in (*advice.do, *advice.dont)}
        used |= {advice.note.source.key for advice in content.advice().values() if advice.note}
        used |= {line.source.key for sections in content.guide().values() for lines in sections.values() for line in lines}
        used |= {about.what_it_is.source.key for about in content.about().values()}
        self.assertEqual(set(content.sources()) - used, set())

    def test_every_photo_file_exists_and_is_credited(self):
        from django.contrib.staticfiles import finders
        for injury_id, photos in content.photos().items():
            for photo in photos:
                self.assertIsNotNone(finders.find(photo.file), photo.file)
                self.assertTrue(photo.credit and photo.licence and photo.page.startswith("https://"), photo.file)

    def test_data_page_shows_the_honest_score(self):
        page = self.client.get(reverse("triage:how"))
        self.assertContains(page, "graded honestly")
        self.assertContains(page, "93%")  # the leaky first score, told as a mistake we caught

    def test_guide_page_lists_every_injury(self):
        page = self.client.get(reverse("triage:injury_list"))
        for injury_id in engine.load_content().injuries:
            self.assertContains(page, f'id="{injury_id}"')


class WhatUnsureTests(TestCase):
    def test_not_sure_shows_the_safety_note(self):
        self.client.post(reverse("triage:who"), {"who": "me"})
        page = self.client.get(reverse("triage:what") + "?unsure=1")
        self.assertContains(page, 'href="tel:112"')
        self.assertContains(page, "call 112 now")


class TappedPartAndPhotoTests(TestCase):
    def test_tapping_leg_names_the_leg_in_questions(self):
        self.client.post(reverse("triage:who"), {"who": "me"})
        self.client.post(reverse("triage:what"), {"category": "fell"})
        self.client.post(reverse("triage:danger"), {c.id: "no" for c in content.danger_checks()})
        self.client.post(reverse("triage:where"), {"place": "leg"})
        self.assertEqual(self.client.session["flow"]["part"], "leg")

    def test_a_sure_photo_answers_its_question_and_an_unsure_one_does_not(self):
        from triage import views
        sure = {"photo_scores": {"abrasion": 0.9, "bruise": 0.1}, "photo_sure": True, "category": "fell"}
        # why: the model can read a mild burn as a graze; in a burn check that "graze" must not count
        self.assertEqual(views.photo_given({**sure, "category": "burned"}), {})
        self.assertIsNone(views.photo_top({**sure, "category": "burned"}))
        self.assertEqual(views.photo_given(sure), {"cut_q": "yes", "scrape_q": "yes"})
        self.assertEqual(views.photo_given({**sure, "photo_sure": False}), {})
        self.assertEqual(views.photo_given({"photo_scores": {"burn": 0.9}, "photo_sure": True}), {})
        self.assertEqual(views.photo_given({}), {})
