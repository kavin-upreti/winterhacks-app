"""python manage.py build_hindi: translate every text Patti can show into data/hi.json with Amazon Bedrock.

It visits every page (as "me" and as "someone else", so both "you" and "they" wording is covered),
walks a check through every category, and asks Nova only for texts hi.json doesn't have yet.
Afterwards, read hi.json and fix anything that sounds wrong: the file is the source of truth.
"""

import random

from django.core.management.base import BaseCommand
from django.test import Client
from django.test.utils import setup_test_environment
from django.urls import reverse

from triage import content, engine, hindi, hindi_parts

ANSWER_RUNS = 15  # random answer paths per category and person, to reach most questions and results


class Command(BaseCommand):
    help = "Translate all of Patti's text into Hindi (data/hi.json) with Amazon Bedrock (Nova Pro)."

    def handle(self, *args, **options):
        setup_test_environment()  # why: lets the test client visit pages without a running server
        texts: dict[str, None] = {}
        for page in self.pages():
            for text in hindi.texts_in(page):
                texts.setdefault(text)
        have = dict(hindi.catalog())
        # why: sentences naming a body part come from hand-written templates, never from the model
        have.update(hindi_parts.translations(have))
        missing = [t for t in texts if t not in have]
        self.stdout.write(f"{len(texts)} texts on Patti's pages, {len(missing)} not in hi.json yet")
        have.update(hindi.translate_many(missing))
        have.update(hindi_parts.translations(have))  # again: a new plain sentence may have just been translated
        still_missing = [t for t in texts if t not in have]
        hindi.save_catalog(have)
        self.stdout.write(f"wrote {len(have)} translations to {hindi.CATALOG}")
        if still_missing:
            self.stderr.write(f"{len(still_missing)} texts failed; run the command again to retry them")

    def pages(self):
        """The HTML of every page and of many check paths."""
        rng = random.Random(7)  # why: the same paths every run, so runs are repeatable
        plain = Client()
        for name in ("home", "who", "injury_list", "myths", "prepare", "guess", "how"):
            yield plain.get(reverse(f"triage:{name}")).content.decode()
        who_client = Client()
        who_client.post(reverse("triage:who"), {"who": "me"})
        yield who_client.get(reverse("triage:what") + "?unsure=1").content.decode()
        for injury in engine.load_content().injuries:
            yield plain.get(reverse("triage:injury_page", args=[injury])).content.decode()
        yield from self.parts()
        for who in ("me", "someone", "child"):
            for category in content.categories():
                for run in range(ANSWER_RUNS):
                    yield from self.check_path(who, category, rng, danger_yes=run == 0)

    def parts(self):
        """Texts random check paths may never reach: every hint picture and every "what it is" line."""
        from django.template.loader import render_to_string

        from triage import views
        from triage.wording import person

        for hint in sorted(views.hint_pictures()):
            yield render_to_string(f"triage/hints/{hint}.html")
        for about in content.about().values():
            for you in (True, False):
                yield f"<p>{person(about.what_it_is, you)}</p>"
        yield from self.part_texts()
        from triage import views as triage_views
        yield "".join(f"<strong>{words}</strong>" for words in triage_views.STORY_ANSWER_WORDS.values())
        yield '<p class="eyebrow">You mentioned something like this. Please check it.</p>'
        for saw in triage_views.PHOTO_WORDS.values():
            yield f'<p class="photo-saw">Your photo looks like {saw}, like this one. Patti has used that, and asks only what a photo can\'t show. <span>Example photo:</span></p>'
        yield render_to_string("triage/_about.html", {"about_card": True, "photo": content.photos()["bruise"][0],
                                                       "found": engine.result(engine.start(known_injury="bruise"))})

    def part_texts(self):
        """Every sentence with a body part filled in ("your ankle"), since Hindi is looked up by whole sentence."""
        from triage.wording import PARTS, SIDES, Speaker, part_phrase, person

        with_part = hindi_parts.texts_with_a_part()
        for part in PARTS:
            for you in (True, False):
                yield "".join(f"<p>{person(text, Speaker(you, part))}</p>" for text in with_part)
                for side in ("", *SIDES):
                    yield f"<p>Most likely, for {part_phrase(you, part, side)}</p>"
            for category in content.WHERE_CATEGORIES:
                for side in ("", *SIDES):
                    label = content.categories()[category].label
                    yield f"<p>{label}, {' '.join(word for word in (side, part) if word)}</p>"

    def check_path(self, who: str, category: str, rng: random.Random, danger_yes: bool):
        """One check from start to the advice, answering at random. Yields each page's HTML."""
        client = Client()
        client.post(reverse("triage:who"), {"who": who})
        yield client.get(reverse("triage:what")).content.decode()
        client.post(reverse("triage:what"), {"category": category})
        page = client.get(reverse("triage:danger"))
        yield page.content.decode()
        checks = page.context["checks"]
        replies = {c.id: "no" for c in checks}
        if danger_yes:
            # why: the emergency page and its "while you wait" steps need visiting too
            replies = {c.id: "yes" for c in checks}
        page = client.post(reverse("triage:danger"), replies, follow=True)
        yield page.content.decode()
        if danger_yes:
            return
        context = page.context or {}
        if "bites" in context:
            page = client.post(reverse("triage:which_bite"), {"injury": rng.choice(context["bites"]).id}, follow=True)
        elif "places" in context:
            page = client.post(reverse("triage:where"), {"place": rng.choice(list(context["places"])).id}, follow=True)
            yield page.content.decode()
        if page.request["PATH_INFO"] == reverse("triage:photo"):
            yield page.content.decode()
            page = client.post(reverse("triage:photo"), {"skip": "1"}, follow=True)
        for _ in range(20):
            yield page.content.decode()
            question = (page.context or {}).get("question")
            if question is None:
                break
            reply = rng.choice(["yes", "no", "no", "not_sure"])
            page = client.post(reverse("triage:question"), {"question": question.id, "reply": reply}, follow=True)
        yield client.get(reverse("triage:slip")).content.decode()
        yield client.get(reverse("triage:result")).content.decode()
        yield client.get(reverse("triage:likely")).content.decode()
