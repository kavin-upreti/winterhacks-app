"""The screens of the injury check, in the order people see them.

Progress lives in the visitor's session (a temporary per-browser memory): no accounts, nothing saved.
  session["flow"]  = what they told us before the questions (child, category, photo result, ...)
  session["check"] = the akinator's state (engine.Check as a plain dict)
"""

import json
import logging
from dataclasses import asdict
from functools import cache
from pathlib import Path
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.cache import patch_cache_control, patch_vary_headers
from django.views.decorators.http import require_POST

from triage import content, engine, games, hindi, photo, speech, understand, wording
from triage.wording import is_you, part_phrase, person

log = logging.getLogger(__name__)

BITE_CATEGORY = "bitten"
# why: a bite or a cold injury is never really a burn or a cut, so when no injury in these
# categories fits well, injuries from other categories must not creep in and take over
CLOSED_CATEGORIES = (BITE_CATEGORY, "cold")
REPLIES = (engine.YES, engine.NO, engine.NOT_SURE)


# ---------- session helpers ----------


def get_flow(request) -> dict:
    return request.session.get("flow", {})


def save_flow(request, **values) -> None:
    request.session["flow"] = {**get_flow(request), **values}


def get_check(request) -> engine.Check | None:
    """The saved check, or None if there is none or it's from an older version of the app."""
    saved = request.session.get("check")
    if not saved:
        return None
    try:
        check = engine.Check(**saved)
    except TypeError:
        return None
    # why: an old cookie may know different injuries, or lack what undo needs: start over instead of crashing
    if set(check.scores) != set(engine.load_content().injuries) or not check.start_with:
        return None
    return check


def save_check(request, check: engine.Check) -> None:
    request.session["check"] = asdict(check)


def begin_questions(request, known_injury: str | None = None):
    """Start the akinator with everything we know so far, then go to the first question."""
    flow = get_flow(request)
    if known_injury:
        check = engine.start(
            child=flow.get("child", False), known_injury=known_injury, given=flow.get("story_answers") or {},
            ask_first=flow.get("story_ask_first") or [],
        )
    else:
        check = engine.start(
            category=flow.get("category"),
            child=flow.get("child", False),
            photo_scores=flow.get("photo_scores"),
            # why: a sure photo that doesn't fit what happened only nudges, like an unsure one
            photo_sure=photo_top(flow) is not None,
            ruled_out=ruled_out_for(flow),
            ask_first=flow.get("story_ask_first") or [],
            # why: where_given only counts for the categories that ask "Where does it hurt?"
            # why: later wins: the category, then the place (a tap, or only the "yes" part when read from their words)
            given={
                **(flow.get("story_answers") or {}),
                **photo_given(flow),
                **category_given(flow.get("category")),
                **(flow.get("where_given") or {} if flow.get("category") in content.WHERE_CATEGORIES else {}),
            },
        )
    save_check(request, check)
    return redirect("triage:question")


# why: a photo the model is SURE about answers the matching "what does it look like" question, the way
# their words do; an unsure photo only nudges the list. Burns and bites have no such question.
PHOTO_ANSWERS = {
    "abrasion": {"cut_q": "yes", "scrape_q": "yes"},
    "cut": {"cut_q": "yes"},
    "bruise": {"dark_skin_patch": "yes"},
}
PHOTO_WORDS = {"abrasion": "a graze (skin rubbed off)", "cut": "a cut", "bruise": "a bruise", "burn": "a burn", "insect_bite": "an insect bite"}


# why: the model's biggest mix-up is a mild burn read as a graze; what the person told us outranks the photo,
# so a "sure" photo only counts as sure when it fits what happened
PHOTO_FITS = {
    "abrasion": {"cut", "fell", "hit"}, "cut": {"cut", "fell", "hit"}, "bruise": {"fell", "hit", "cut"},
    "burn": {"burned"}, "insect_bite": {"bitten"},
}


def photo_top(flow: dict) -> str | None:
    """What a sure photo showed ("abrasion"), or None when there was no photo, the model wasn't sure,
    or the photo doesn't fit what happened (a "graze" photo in a burn check)."""
    scores = flow.get("photo_scores") or {}
    if not flow.get("photo_sure") or not scores:
        return None
    top = max(scores, key=scores.get)
    return top if flow.get("category") in PHOTO_FITS.get(top, set()) else None


# the injury whose guide photo shows each kind the photo model knows
PHOTO_REFERENCE = {"abrasion": "scrape", "cut": "cut_small", "bruise": "bruise", "burn": "burn_small", "insect_bite": "insect_bite"}


def photo_reference(kind: str | None) -> content.Photo | None:
    """Our own guide photo of what their photo looked like, so they can compare for themselves."""
    photos = content.photos().get(PHOTO_REFERENCE.get(kind or "", ""), ())
    return photos[0] if photos else None


def photo_given(flow: dict) -> dict[str, str]:
    """The answers a sure photo gives, e.g. {"cut_q": "yes", "scrape_q": "yes"} for a graze."""
    return dict(PHOTO_ANSWERS.get(photo_top(flow) or "", {}))


def ruled_out_for(flow: dict) -> list[str]:
    """What the danger step ruled out, plus every other category's injuries for a closed category."""
    ruled_out = set(flow.get("ruled_out") or [])
    category = flow.get("category")
    if category in CLOSED_CATEGORIES:
        ruled_out |= {i.id for i in engine.load_content().injuries.values() if category not in i.categories}
    return sorted(ruled_out)


def category_given(category_id: str | None) -> dict[str, str]:
    """The answers a category implies, e.g. {"cut_q": "yes"} for "Cut, skin rubbed off, or poked"."""
    category = content.categories().get(category_id)
    return dict(category.given) if category else {}


# ---------- screens ----------


def home(request):
    return render(request, "triage/home.html", {"categories": content.categories().values()})


def who(request):
    """Step 1: who's hurt. A new check always starts here, so old progress is cleared."""
    if request.method == "POST":
        who_is_hurt = request.POST.get("who")
        if who_is_hurt in ("me", "child", "someone"):
            request.session.flush()
            save_flow(request, who=who_is_hurt, child=who_is_hurt == "child")
            return redirect("triage:what")
    return render(request, "triage/who.html")


def what(request):
    """Step 2: what happened."""
    if "child" not in get_flow(request):
        return redirect("triage:who")
    message = ""
    if request.method == "POST":
        story = (request.POST.get("story") or "").strip()
        category = request.POST.get("category")
        found = understand.Understood()
        if story and not category:
            found, message = read_story(story)
            category = found.category
        if category in content.categories():
            # why: a new category means a new check: forget any photo, danger and story answers from before
            save_flow(
                request, category=category, photo_scores=None, photo_sure=False, danger_ok=False, danger_hits=[],
                # why: a place read from their words ("my knee") skips the where screen, but only its "yes" part
                # counts: its "no"s (e.g. "not the nose") would close gates and hide warning signs nobody denied
                where_given=story_place_given(found.place), where_place=found.place, place_from_story=bool(found.place),
                part=found.part, side=found.side,
                story_danger=found.danger, story_bite=found.bite, story_answers=found.answers,
                story_ask_first=found.ask_first,
                from_story=bool(found.category),
            )
            return redirect("triage:danger")
    return render(
        request, "triage/what.html",
        {
            "categories": content.categories().values(), "message": message, "max_story": understand.MAX_TEXT,
            "unsure": request.GET.get("unsure") == "1",
        },
    )


def story_place_given(place_id: str | None) -> dict[str, str]:
    """The answers a place read from their words gives: only the yes ones (e.g. {"limb": "yes"} for a knee)."""
    place = content.places().get(place_id or "")
    return {question: reply for question, reply in place.given if reply == engine.YES} if place else {}


# answers read from their words that skip a question, in a few words, so they can see (and undo) them
STORY_ANSWER_WORDS = {
    ("sun", "no"): "not from the sun",
    ("cut_q", "yes"): "the skin is broken",
    ("scrape_q", "yes"): "skin rubbed off",
    ("twisted", "yes"): "it twisted",
    ("head_hit", "yes"): "hit the head too",
    ("nose_q", "yes"): "a nosebleed",
    ("eye_q", "yes"): "around the eye",
    ("tooth_q", "yes"): "a hurt tooth",
}


def understood_answers(flow: dict) -> list[str]:
    """'not from the sun', ...: the answers we took from their words instead of asking."""
    if not flow.get("from_story"):
        return []
    answers = (flow.get("story_answers") or {}).items()
    return [STORY_ANSWER_WORDS[pair] for pair in answers if pair in STORY_ANSWER_WORDS]


def understood_line(flow: dict) -> str:
    """'Bitten or stung: Dog bite or scratch', so they can check what we read from their words ("" = they tapped)."""
    if not flow.get("from_story"):
        return ""
    line = content.categories()[flow["category"]].label
    bite = engine.load_content().injuries.get(flow.get("story_bite") or "")
    place = content.places().get(flow.get("where_place") or "")
    if flow.get("part") and flow["category"] in content.WHERE_CATEGORIES:
        line = f"{line}, {' '.join(word for word in (flow.get('side'), flow['part']) if word)}"
    elif place and flow.get("place_from_story") and flow["category"] in content.WHERE_CATEGORIES:
        line = f"{line}, {place.label.lower()}"
    return f"{line}: {bite.name}" if bite else line


def read_story(story: str) -> tuple[understand.Understood, str]:
    """Ask Bedrock what happened. Returns what it found, and a message for the page if it found nothing."""
    try:
        found = understand.understand(story)
    except (BotoCoreError, ClientError, ValueError) as error:
        # why: only the error type, never a traceback or message that could carry the user's words
        log.warning("reading the story failed: %s", type(error).__name__)
        return understand.Understood(), "couldnt_read"
    return found, "" if found.category else "couldnt_tell"


def danger(request):
    """Step 3: danger check. Any yes or not sure goes straight to the emergency page."""
    category = get_flow(request).get("category")
    if category not in content.categories():
        return redirect("triage:what")
    flow = get_flow(request)
    checks = content.danger_checks_for(category)
    # why: a danger their own words named is always shown, even if it belongs to another category
    checks += [c for c in content.danger_checks() if c.id in (flow.get("story_danger") or []) and c not in checks]
    error = ""
    if request.method == "POST":
        replies = [request.POST.get(check.id) for check in checks]
        if all(reply in REPLIES for reply in replies):
            hits = [check.id for check, reply in zip(checks, replies, strict=True) if reply in (engine.YES, engine.NOT_SURE)]
            # why: save both every time, so going back and answering differently never leaves old answers behind
            ruled_out = [check.injury for check in checks if check.injury and check.id not in hits]
            save_flow(request, danger_hits=hits, danger_ok=not hits, ruled_out=ruled_out)
            if hits:
                return redirect("triage:emergency")
            if category == BITE_CATEGORY:
                # why: if their words already named what bit them (and the danger step didn't rule it out), skip the picker
                bite = get_flow(request).get("story_bite")
                if bite and bite not in ruled_out:
                    return begin_questions(request, known_injury=bite)
                return redirect("triage:which_bite")
            # why: only a place from their words skips it; a tapped place is asked again after going back
            if category in content.WHERE_CATEGORIES and not flow.get("place_from_story"):
                return redirect("triage:where")
            if content.categories()[category].photo_helps:
                return redirect("triage:photo")
            return begin_questions(request)
        error = "Please answer every question."
    return render(
        request,
        "triage/danger.html",
        {
            "category": content.categories()[category], "checks": checks, "error": error,
            # why: danger signs their words mentioned start ticked "yes"; they still see and confirm every answer
            "prefilled": flow.get("story_danger") or [],
            "understood": understood_line(flow),
            "understood_answers": understood_answers(flow),
        },
    )


def which_bite(request):
    """Bites: people usually know what bit them, so we ask instead of guessing."""
    flow = get_flow(request)
    if flow.get("category") != BITE_CATEGORY or not flow.get("danger_ok"):
        return redirect("triage:what")
    # why: hide what the danger step already ruled out (they said a snake did NOT bite them)
    ruled_out = flow.get("ruled_out") or []
    bites = [
        i for i in engine.load_content().injuries.values() if BITE_CATEGORY in i.categories and i.id not in ruled_out
    ]
    if request.method == "POST":
        picked = request.POST.get("injury")
        if picked in {bite.id for bite in bites}:
            return begin_questions(request, known_injury=picked)
        if picked == "unknown":
            return redirect("triage:photo")
    return render(request, "triage/which_bite.html", {"bites": bites})


def where(request):
    """Falls and hits: one "Where does it hurt?" tap instead of five yes/no questions."""
    flow = get_flow(request)
    category = flow.get("category")
    if category not in content.WHERE_CATEGORIES or not flow.get("danger_ok"):
        return redirect("triage:what")
    if request.method == "POST":
        place = content.places().get(request.POST.get("place"))
        if place:
            flow = get_flow(request)
            # why: tapping a different place than the part they typed ("knee", then "Arm") means the part was wrong
            keep_part = wording.PARTS.get(flow.get("part") or "") == place.id
            save_flow(
                request, where_given=dict(place.given), where_place=place.id, place_from_story=False,
                # why: tapping "Leg, knee, ankle or foot" still tells us it's a leg; say "your leg", not "the arm or leg"
                part=flow.get("part") if keep_part else (place.id if place.id in wording.PARTS else ""),
                side=flow.get("side") if keep_part else "",
            )
            if content.categories()[category].photo_helps:
                return redirect("triage:photo")
            return begin_questions(request)
    return render(request, "triage/where.html", {"places": content.places().values()})


def photo_step(request):
    """Step 4 (optional): a photo. Too dark/blurry -> try again; not recognised -> carry on without it."""
    if not get_flow(request).get("danger_ok"):
        return redirect("triage:what")
    message = ""
    if request.method == "POST":
        if "skip" in request.POST:
            # why: "skip" after a "not recognised" photo must not reuse an older photo's scores
            save_flow(request, photo_scores=None, photo_sure=False)
            return begin_questions(request)
        upload = request.FILES.get("photo")
        result = photo.check_upload(upload) if upload else None
        if result is None:
            message = "unreadable"
        elif result.status in ("too_dark", "too_blurry"):
            message = result.status
        elif result.status == "not_recognised":
            return render(request, "triage/photo.html", {"message": "not_recognised", "can_continue": True})
        else:
            save_flow(request, photo_scores=result.scores, photo_sure=result.status == "sure")
            return begin_questions(request)
    return render(request, "triage/photo.html", {"message": message})


def question(request):
    """Step 5: the akinator, one question at a time."""
    check = get_check(request)
    if check is None:
        return redirect("triage:who")
    if request.method == "POST":
        question_id, reply = request.POST.get("question"), request.POST.get("reply")
        if question_id in engine.load_content().questions and reply in REPLIES:
            engine.answer(check, question_id, reply)
            save_check(request, check)
        return redirect("triage:question")

    next_up = engine.next_question(check)
    if next_up is None:
        return redirect("triage:result")
    return render(
        request,
        "triage/question.html",
        {
            "question": next_up,
            "progress": engine.progress(check),
            "last_answered": (engine.user_answers(check) or [""])[-1],
            "hint": f"triage/hints/{next_up.id}.html" if next_up.id in hint_pictures() else "",
            # why: a warning sign their words seemed to mention is asked first; saying so shows we listened
            "from_words": next_up.id in (check.start_with.get("ask_first") or []),
            "photo_saw": PHOTO_WORDS.get(photo_top(get_flow(request)) or ""),
            "photo_like": photo_reference(photo_top(get_flow(request))),
            # why: keep the first-aid step in view, so they keep cooling or pressing while they answer
            "category": content.categories().get(get_flow(request).get("category")),
            **thinking(check),
        },
    )


HINTS_DIR = Path(__file__).resolve().parent / "templates" / "triage" / "hints"


@cache
def hint_pictures() -> frozenset[str]:
    """Question ids that have a "looks like this" picture (templates/triage/hints/<id>.html)."""
    return frozenset(path.stem for path in HINTS_DIR.glob("*.html"))


# why: the meter runs a bit past the hospital mark, so that mark isn't squashed against the end
METER_MAX = engine.POINTS_FOR["hospital_now"] + 1
COULD_BE_SHOWN = 4
# why: below this share nothing is really ahead yet, and four equal bars read as "no idea" (it isn't sure yet)
LEADS_AT = 0.2


def meter_percent(points: int) -> int:
    return round(min(points, METER_MAX) / METER_MAX * 100)


def thinking(check: engine.Check) -> dict:
    """What Patti is 'thinking' beside the question: warning-sign points and the likeliest injuries.

    Each number comes as now and one answer ago, so the page can animate the change.
    why: watching the list narrow and the warning signs add up is what makes the questions feel
    like a game, and it shows people why they're being asked.
    """
    before = engine.undo(check) if engine.user_answers(check) else None
    seen = bool(check.start_with.get("photo_sure"))
    level = engine.urgency_from_points(check.points)
    return {
        "meter": {
            "to": meter_percent(check.points),
            "from": meter_percent(before.points if before else check.points),
            "attention": level != "home",
            "level": level,
            "points": check.points,
            "doctor_at": meter_percent(engine.POINTS_FOR["doctor_today"]),
            "hospital_at": meter_percent(engine.POINTS_FOR["hospital_now"]),
        },
        # why: before their first answer the list is a guess from nothing (e.g. "bump on the head" for a sore knee),
        # unless a photo the model was sure about already told Patti what it looks like
        "could_be": could_be(check, before) if (before or seen) and leading(check) else [],
        "started": bool(before or seen),
        "ruled_out": ruled_out_since(check, before),
    }


def leading(check: engine.Check) -> bool:
    """True once one injury holds enough of the score to be worth showing as a guess."""
    return max(engine.shares(check).values()) >= LEADS_AT


def bar_widths(check: engine.Check) -> dict[str, int]:
    """Each likely injury's bar width in %, with the top one at 100%."""
    top = engine.most_likely(check, limit=COULD_BE_SHOWN)
    if not top:
        return {}
    best_share = top[0][1]
    return {injury.id: round(share / best_share * 100) for injury, share in top}


def could_be(check: engine.Check, before: engine.Check | None) -> list[dict]:
    now = bar_widths(check)
    then = bar_widths(before) if before else now
    names = engine.load_content().injuries
    # why: an injury that wasn't in the last list grows from nothing
    return [
        {"name": names[i].name, "to": width, "from": then.get(i, 0), "top": n == 0}
        for n, (i, width) in enumerate(now.items())
    ]


def ruled_out_since(check: engine.Check, before: engine.Check | None) -> list[str]:
    """Names that were in the last list and are now very unlikely (not just pushed down the list)."""
    if before is None:
        return []
    still_likely = {injury.id for injury, _ in engine.most_likely(check, limit=len(check.scores))}
    names = engine.load_content().injuries
    return [names[i].name for i in bar_widths(before) if i not in still_likely]


@require_POST
def undo(request):
    check = get_check(request)
    # why: only undo the answer the user saw as "last", so a double-tap can't take back two answers
    if check and engine.user_answers(check) and engine.user_answers(check)[-1] == request.POST.get("last"):
        save_check(request, engine.undo(check))
    return redirect("triage:question")


def likely(request):
    """'Show me what it could be' at any point."""
    check = get_check(request)
    if check is None:
        return redirect("triage:who")
    options = [(injury, round(share * 100)) for injury, share in engine.most_likely(check)]
    return render(request, "triage/likely.html", {"options": options})


def result(request):
    """Step 6: the advice. If they skipped early, say so and offer to answer a few more."""
    check = get_check(request)
    if check is None:
        return redirect("triage:who")
    found = engine.result(check)
    stopped_early = engine.next_question(check) is not None
    about = content.about().get(found.best.advice_group)
    flow = get_flow(request)
    photo = injury_photo(found.best.id, flow.get("category"))
    part = result_part(flow, found)
    return render(
        request,
        "triage/result.html",
        {
            "found": found,
            "advice": content.advice().get(found.best.advice_group),
            "advice_group": found.best.advice_group,
            "timer": content.timers().get(found.best.advice_group),
            "cut_advice": cut_advice(check, found),
            "about": about,
            "photo": photo,
            # why: the note moves into the about card only when that card is shown, so it's never lost
            "about_card": bool(about or photo),
            "part_phrase": part_phrase(flow.get("who") == "me", part, flow.get("side") or ""),
            "you": wording.Speaker(flow.get("who") == "me", part),
            # why: the extra cut box may be a cut somewhere else, so it never names the part
            "you_plain": wording.Speaker(flow.get("who") == "me"),
            "listen_with_part": bool(part),
            "warning_signs": warning_signs(found.best),
            "unsure_signs": engine.unsure_signs(check) if found.urgency == "home" else [],
            "stopped_early": stopped_early,
        },
    )


def injury_photo(injury_id: str, category: str | None) -> content.Photo | None:
    """The main photo for the result page (None = no photo). Credits and licences live in photos.csv."""
    # why: a small cut and a scrape share their advice, so the engine never asks which; after a fall it's usually a scrape
    if injury_id == "cut_small" and category in content.WHERE_CATEGORIES:
        injury_id = "scrape"
    found = content.photos().get(injury_id, ())
    return found[0] if found else None


WOUND_GROUPS = ("wound_clean_cover", "wound_stitches", "wound_hospital", "puncture_care", "splinter_care")


# questions whose "yes" means the injury is NOT on an arm or leg
NOT_A_LIMB = ("head_hit", "body_q", "face_q", "eye_q", "nose_q", "tooth_q")


def result_part(flow: dict, found: engine.Result) -> str:
    """The part they named, if it fits the most likely injury ("" for "your left ankle: Bump on the head")."""
    part = flow.get("part") or ""
    cells = engine.load_content().cells
    if any(cells.get((found.best.id, question)) == "y" for question in NOT_A_LIMB):
        return ""
    return part


def cut_advice(check: engine.Check, found: engine.Result) -> content.Advice | None:
    """Basic wound steps when there's also a cut but the main result is something else (e.g. a head bump).

    why: a fall can cause two injuries; the engine picks one best match, so the cut's first aid would be lost.
    """
    if check.start_with.get("category") not in content.WHERE_CATEGORIES or found.best.advice_group in WOUND_GROUPS:
        return None
    said = lambda question_id: check.answers.get(question_id) in (engine.YES, engine.NOT_SURE)
    if not said("cut_q"):
        return None
    # why: the cut box must match how bad the cut is, not always say "cover it with a plaster"
    if said("deep_or_face") or said("numb"):
        return content.advice().get("wound_hospital")
    if said("big_cut"):
        return content.advice().get("wound_stitches")
    return content.advice().get("wound_clean_cover")


def warning_signs(injury: engine.Injury) -> list[engine.Question]:
    """The warning-sign questions that apply to this injury: the 'see a doctor if...' list."""
    data = engine.load_content()
    # why: an 'n' cell means "people with this injury usually say no", so that sign isn't part of this injury
    return [q for q in data.questions.values() if q.sign and data.cells.get((injury.id, q.id)) in ("y", "s")]


REPLY_WORDS = {engine.YES: "Yes", engine.NO: "No", engine.NOT_SURE: "Not sure"}
URGENCY_WORDS = {"home": "Care at home", "doctor_today": "See a doctor today", "hospital_now": "Go to a hospital now"}
WHO_WORDS = {"me": "Me (the person using Patti)", "child": "A child", "someone": "Someone else (an adult)"}


def slip(request):
    """A summary to show a doctor or send to family: who, what happened, the answers and Patti's result.

    why: their own typed words are never on it (we never keep them), only what they tapped and answered.
    """
    check = get_check(request)
    if check is None:
        return redirect("triage:who")
    flow = get_flow(request)
    found = engine.result(check)
    you = wording.Speaker(flow.get("who") == "me", result_part(flow, found))
    questions = engine.load_content().questions
    category = content.categories().get(flow.get("category"))
    answers = [(person(questions[q].text, you), REPLY_WORDS[check.answers[q]]) for q in engine.user_answers(check)]
    # why: they only reach a result after answering No to every emergency check, so these were all No
    no_danger = [person(c.text, you) for c in content.danger_checks_for(category.id)] if category else []
    summary = {
        "who": WHO_WORDS.get(flow.get("who"), "Not given"),
        "what": category.label if category else "Not given",
        "urgency": URGENCY_WORDS[found.urgency],
        "best": found.best.name,
        "also": [i.name for i in found.also],
        "answers": answers,
        "no_danger": no_danger,
    }
    return render(request, "triage/slip.html", {**summary, "level": found.urgency, "whatsapp": whatsapp_link(summary)})


def whatsapp_link(summary: dict) -> str:
    """A wa.me link with the summary as text. It opens WhatsApp on their own phone; nothing goes through Patti."""
    lines = [
        "Injury check from Patti (first-aid help, not a diagnosis)",
        f"Who is hurt: {summary['who']}",
        f"What happened: {summary['what']}",
        f"Patti says: {summary['urgency']}",
        f"Most likely: {summary['best']}",
    ]
    if summary["also"]:
        lines.append(f"Could also be: {', '.join(summary['also'])}")
    if summary["answers"]:
        lines.append("")
        lines.append("Answers:")
        lines += [f"- {question} {reply}" for question, reply in summary["answers"]]
    return "https://wa.me/?text=" + quote("\n".join(lines))


def emergency(request):
    """Go to hospital now, with what to do while waiting for each danger they said yes or not sure to."""
    flow = get_flow(request)
    hits = flow.get("danger_hits", [])
    steps = [check for check in content.danger_checks() if check.id in hits]
    category = content.categories().get(flow.get("category"))
    return render(request, "triage/emergency.html", {"steps": steps, "category": category})


def guide_groups() -> list[tuple[content.Category, list[engine.Injury]]]:
    """Every injury under its main "what happened?" category (the first one it lists), in the categories' order."""
    injuries = engine.load_content().injuries.values()
    return [
        (category, [i for i in injuries if i.categories and i.categories[0] == category.id])
        for category in content.categories().values()
    ]


def prepare(request):
    """Be prepared: emergency numbers, what to keep at home, and winter safety."""
    items = content.kit()
    return render(request, "triage/prepare.html", {
        "kit": [i for i in items if i.section == "kit"],
        "medicines": [i for i in items if i.section == "medicine"],
    })


def myths(request):
    """The myth-buster game: true or myth, then the real answer and its source."""
    return render(request, "triage/myths.html", {"myths": content.myths(), "topics": content.MYTH_TOPICS})


def guess(request):
    """Guess the injury: the player asks Patti's questions and turns cards down (see games.py)."""
    data = engine.load_content()
    injuries = [injury for injury in data.injuries.values() if injury.categories]
    asks = games.category_asks(data) + games.question_asks(data)
    return render(request, "triage/guess.html", {
        "cards": [injury_entry(injury) for injury in injuries],
        "asks": asks,
        "secrets": " ".join(games.playable(asks, injuries)),
        "board_size": games.BOARD_SIZE,
    })


def injury_list(request):
    """The full first-aid guide: every injury on one page, with its photos, steps and sources."""
    groups = [(category, [injury_entry(i) for i in injuries]) for category, injuries in guide_groups()]
    return render(request, "triage/injury_list.html", {"groups": groups, "injury_count": sum(len(e) for _, e in groups)})


def guide_sections(injury: engine.Injury) -> list[tuple[str, tuple[content.Step, ...]]]:
    """(heading, lines) for each deeper guide section this injury has, in a fixed order."""
    return [(content.GUIDE_SECTIONS[key], lines) for key, lines in content.guide().get(injury.id, {}).items()]


def injury_entry(injury: engine.Injury) -> dict:
    """Everything the guide shows about one injury: advice, photos, the deeper sections and every source."""
    advice = content.advice().get(injury.advice_group)
    about = content.about().get(injury.advice_group)
    sections = guide_sections(injury)
    lines = [line for _, section in sections for line in section] + ([about.what_it_is] if about else [])
    return {
        "injury": injury,
        "advice": advice,
        "about": about,
        "photos": content.photos().get(injury.id, ()),
        "sections": sections,
        "warning_signs": warning_signs(injury),
        # why: one list of every page behind this injury, so a reader can check any line
        "sources": tuple(dict.fromkeys((advice.sources if advice else ()) + content.unique_sources(lines))),
    }


def injury_page(request, injury_id: str):
    injury = engine.load_content().injuries.get(injury_id)
    if injury is None:
        raise Http404("No such injury")
    return render(
        request,
        "triage/injury_page.html",
        {
            **injury_entry(injury),
            "advice_group": injury.advice_group,
            "timer": content.timers().get(injury.advice_group),
            "category": content.categories().get(injury.categories[0]) if injury.categories else None,
            # why: the other injuries of the same kind, so people can compare and move around the guide
            "related": [
                i for i in engine.load_content().injuries.values()
                if i.categories and injury.categories and i.categories[0] == injury.categories[0] and i.id != injury.id
            ],
        },
    )


LANGUAGE_COOKIE_DAYS = 365


@require_POST
def set_language(request):
    """The हिंदी / English button: remember the choice in a cookie and go back to the same page."""
    language = request.POST.get("lang")
    back = request.POST.get("next") or "/"
    # why: only ever send people back to a page on this site, never to an address someone slipped in
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = "/"
    response = redirect(back)
    if language == "hi":
        response.set_cookie(hindi.COOKIE, "hi", max_age=LANGUAGE_COOKIE_DAYS * 24 * 3600, samesite="Lax")
    else:
        response.delete_cookie(hindi.COOKIE)
    return response


def read_aloud(request, advice_group: str):
    """The steps for one advice group as MP3 audio (Amazon Polly), for the play button under 'What to do'.

    why: the text is built here from our own steps, never sent by the browser, so nobody can make
    our AWS account read out (and pay for) whatever they like.
    """
    advice = content.advice().get(advice_group)
    if advice is None:
        raise Http404("No steps for this advice group")
    you = is_you(request)["you"]
    check = get_check(request)
    if request.GET.get("part") == "1" and check is not None:
        # why: only the result page asks for its own part; guide pages read the plain steps
        you = wording.Speaker(you.you, result_part(get_flow(request), engine.result(check)))
    in_hindi = request.COOKIES.get(hindi.COOKIE) == "hi"
    say = hindi.to_hindi if in_hindi else str
    text = speech.steps_text(
        tuple(say(person(step, you)) for step in advice.do),
        tuple(say(person(step, you)) for step in advice.dont),
        hindi=in_hindi,
    )
    try:
        audio = speech.speak(text, "hi-IN" if in_hindi else "en-IN")
    except (BotoCoreError, ClientError, ValueError):
        log.exception("read aloud failed for %s", advice_group)
        return HttpResponse("Reading aloud isn't working right now.", status=503, content_type="text/plain")
    response = HttpResponse(audio, content_type="audio/mpeg")
    # why: private = only this browser keeps it (the words depend on "you" / "they" from this visitor's session)
    patch_cache_control(response, private=True, max_age=3600)
    patch_vary_headers(response, ["Cookie"])
    return response


MODEL_REPORT = Path(__file__).resolve().parent / "data" / "model_report.json"
CLASS_NAMES = {
    "abrasion": "Graze", "bruise": "Bruise", "burn": "Burn", "cut": "Cut", "insect_bite": "Insect bite", "not_injury": "Not an injury",
}


def model_report() -> dict | None:
    """The photo classifier's grades (made by `python -m classifier.report`), or None if the file is missing or broken."""
    try:
        report = json.loads(MODEL_REPORT.read_text())
    except (OSError, ValueError):
        log.warning("model_report.json missing or unreadable; the data page hides the classifier part")
        return None
    # why: a half-written or hand-edited report must hide the section, not crash the page
    try:
        classes = report["classes"]
        splits = report["splits"]
        biggest = max(report["distinct_per_class"].values())
        report["names"] = [CLASS_NAMES.get(c, c) for c in classes]
        report["bars"] = [
            (CLASS_NAMES.get(c, c), n, round(100 * n / biggest)) for c, n in sorted(report["distinct_per_class"].items(), key=lambda kv: -kv[1])
        ]
        report["accuracy"] = round(100 * sum(s["accuracy"] for s in splits) / len(splits))
        report["accuracy_low"] = round(100 * min(s["accuracy"] for s in splits))
        report["accuracy_high"] = round(100 * max(s["accuracy"] for s in splits))
        report["sure_share"] = round(100 * sum(s["sure_share"] for s in splits) / len(splits))
        report["sure_accuracy"] = round(100 * sum(s["sure_accuracy"] for s in splits) / len(splits))
        rows = []
        for name, row in zip(report["names"], report["confusion"], strict=True):
            total = sum(row) or 1
            # why: shade by the share of that row, so a big class doesn't look worse just for having more photos
            rows.append((name, [(n, round(100 * n / total), other) for n, other in zip(row, report["names"], strict=True)]))
        report["rows"] = rows
    except (KeyError, ValueError, ZeroDivisionError, TypeError):
        log.warning("model_report.json has bad contents; the data page hides the classifier part")
        return None
    return report


def how_patti_knows(request):
    """The data behind Patti: where every line comes from, and how well the photo check really does."""
    data = engine.load_content()
    steps = [line for a in content.advice().values() for line in (*a.do, *a.dont, *([a.note] if a.note else []))]
    guide_lines = list(dict.fromkeys(line for sections in content.guide().values() for lines in sections.values() for line in lines))
    used: dict[str, int] = {}
    about_lines = [about.what_it_is for about in content.about().values()]
    for line in steps + guide_lines + about_lines:
        used[line.source.key] = used.get(line.source.key, 0) + 1
    by_publisher: dict[str, list[tuple[content.Source, int]]] = {}
    for source in content.sources().values():
        by_publisher.setdefault(source.publisher, []).append((source, used.get(source.key, 0)))
    return render(request, "triage/how.html", {
        "injury_count": len(data.injuries),
        "question_count": len(data.questions),
        "step_count": len(steps),
        "guide_count": len(guide_lines),
        "source_count": len(content.sources()),
        "photo_count": sum(len(p) for p in content.photos().values()),
        "publishers": sorted(by_publisher.items(), key=lambda kv: -sum(n for _, n in kv[1])),
        "report": model_report(),
    })
