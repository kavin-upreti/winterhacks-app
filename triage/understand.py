"""Read what happened in the user's own words with Amazon Bedrock (Nova 2 Lite), and turn it into OUR answers.

The model never writes advice. It only picks from our own lists (categories, danger checks, bites, questions),
and we check every id it returns. Safety rules:
  * danger checks it finds start ticked on the danger screen, where the person confirms every answer
  * a warning sign it finds is never counted on its own: that question is asked FIRST, so the person confirms it
    (a made-up "deep cut on the palm" must not send someone to hospital, and a real "nose bleeding a lot" is asked)
  * plain questions (seriousness 0) may be "yes" or "no", because they only help tell injuries apart
The text is sent once and never saved.
"""

import json
import logging
import os
from dataclasses import dataclass, field
from functools import cache

import boto3
from botocore.config import Config
from botocore.exceptions import NoCredentialsError

from triage import content, engine, wording

log = logging.getLogger(__name__)

MODEL_ID = "global.amazon.nova-2-lite-v1:0"  # why: plain "amazon.nova-2-lite-v1:0" needs this inference profile
MAX_TEXT = 500  # characters we accept from the user; enough for "what happened", cheap to send
CLIENT_CONFIG = Config(connect_timeout=5, read_timeout=20, retries={"max_attempts": 2})


@dataclass
class Understood:
    category: str | None = None
    danger: list[str] = field(default_factory=list)  # danger check ids the text says yes to
    bite: str | None = None  # the bite or sting injury id, when the text names what bit them
    answers: dict[str, str] = field(default_factory=dict)  # question id -> "yes" / "no"
    place: str | None = None  # the "Where does it hurt?" choice, when the text says where (e.g. "knee" -> leg)
    ask_first: list[str] = field(default_factory=list)  # warning signs the text seems to mention: asked first
    part: str = ""  # the body part their words named, from wording.PARTS (e.g. "ankle"), or ""
    side: str = ""  # "left" / "right" when their words said it


def plain(text: str) -> str:
    """The text with each {part|...} slot read as its plain words ("an arm or leg"), so the model isn't confused."""
    return wording.PART_PLACEHOLDER.sub(lambda match: match.group(3), text)


@cache
def bedrock():
    """One Bedrock client for the whole app (its own Session, like speech.polly)."""
    session = boto3.session.Session()
    region = os.environ.get("AWS_REGION", "ap-southeast-2")
    return session.client("bedrock-runtime", region_name=region, config=CLIENT_CONFIG)


def instructions() -> str:
    """The model's instructions, listing every id it may use."""
    data = engine.load_content()
    categories = "\n".join(f"- {c.id}: {c.label}" for c in content.categories().values())
    dangers = "\n".join(f"- {d.id}: {plain(d.text)}" for d in content.danger_checks())
    bites = "\n".join(f"- {i.id}: {i.name}" for i in data.injuries.values() if "bitten" in i.categories)
    questions = "\n".join(f"- {q.id}: {plain(q.text)}" for q in data.questions.values())
    places = "\n".join(f"- {p.id}: {p.label}" for p in content.places().values() if p.id != "other")
    # why: {they}/{them} placeholders read fine to the model as "the hurt person", so they're left in
    return f"""You help a first-aid app. Someone describes an injury in their own words (any language, maybe with spelling mistakes).
Turn it into the app's own answers. Never give advice. Only use the ids listed below.

Categories (pick at most one, or null):
{categories}

Danger checks (list an id ONLY if the text clearly says it is true):
{dangers}

Bites and stings (pick one only if the text names what bit or stung them, else null):
{bites}

Where on the body (pick one only if the text says where it hurts, else null):
{places}

Body part (only if the text names one of these, else null; "ghutna" is knee, "takhna" is ankle, "kalai" is wrist, "ungli" is finger).
Each part goes with the place in brackets; use that place too:
{", ".join(f"{part} ({place})" for part, place in wording.PARTS.items())}
Side: "left" or "right" only if the text says which, else null.

Questions (answer ONLY ones the text clearly answers, with "yes" or "no"; leave out everything else):
{questions}

Rules:
- Be strict. Only use an id when the text says it directly. Don't guess, and leave things out when unsure.
- "A little blood" is NOT the bleeding danger check; that one is only for blood pouring or spurting.
- A big blister is not the same as a big burn; the burn size question is about the whole burn.
- Coming off a bike, cycle, scooter or motorbike, or slipping or tripping, is "fell", even if they don't say "fell".
- A danger check needs everything it asks about: "hit her head" alone is NOT the head danger check (that one needs
  throwing up, passing out, a fit or a headache that won't go away). Answer the question head_hit "yes" instead.
- "Rolled", "sprained", "twisted", "moch" or "mud gaya" means the question twisted is "yes".
- Words like "kaat liya" (bit), "jal gaya" (got burned), "gir gaya" (fell) and "kutta" (dog) are Hindi.

Examples:
Text: "my daughter touched the pressure cooker, small red mark on her finger, no blisters"
{{"category": "burned", "danger": [], "bite": null, "place": null, "answers": {{"blisters": "no", "sun": "no"}}}}
Text: "bandar ne kaat liya, thoda khoon nikla"
{{"category": "bitten", "danger": [], "bite": "monkey_bite", "place": null, "answers": {{}}}}
Text: "he fell from the roof and isn't waking up"
{{"category": "fell", "danger": ["awake"], "bite": null, "place": null, "answers": {{}}}}
Text: "fell off my cycle, my knee is scraped and bleeding a bit"
{{"category": "fell", "danger": [], "bite": null, "place": "leg", "part": "knee", "side": null, "answers": {{"cut_q": "yes", "scrape_q": "yes"}}}}
Text: "my grandpa slipped in the bathroom and hit his head on the wall, he has a bump"
{{"category": "fell", "danger": [], "bite": null, "place": "head", "part": null, "side": null, "answers": {{"head_hit": "yes"}}}}
Text: "twisted my right wrist playing volleyball"
{{"category": "fell", "danger": [], "bite": null, "place": "arm", "part": "wrist", "side": "right", "answers": {{"twisted": "yes"}}}}

Reply with JSON only, no other text:
{{"category": "<id or null>", "danger": ["<id>", ...], "bite": "<id or null>", "place": "<id or null>", "part": "<word or null>", "side": "<left, right or null>", "answers": {{"<question id>": "yes" or "no"}}}}"""


def ask_model(text: str) -> str:
    """Send the text to Nova and return its raw reply. AWS errors (botocore) pass through for the caller."""
    try:
        reply = bedrock().converse(
            modelId=MODEL_ID,
            system=[{"text": instructions()}],
            messages=[{"role": "user", "content": [{"text": text}]}],
            # why: temperature 0 = the same words give the same answers every time
            inferenceConfig={"maxTokens": 400, "temperature": 0},
        )
    except NoCredentialsError:
        bedrock.cache_clear()  # why: same reason as speech.speak: a client made before `aws login` never recovers
        raise
    return reply["output"]["message"]["content"][0]["text"]


def understand(text: str) -> Understood:
    """The user's words -> our answers. Raises ValueError for empty/too-long text or a reply we can't read."""
    text = text.strip()
    if not text:
        raise ValueError("no text")
    # why: browsers count a line break as 1 character for maxlength but send it as 2 ("\r\n")
    if len(text.replace("\r\n", "\n")) > MAX_TEXT:
        raise ValueError(f"text is longer than {MAX_TEXT} characters")
    return checked(ask_model(text))


def checked(raw_reply: str) -> Understood:
    """Parse the model's JSON and keep only known ids, applying the 'only more careful' rule."""
    # why: models sometimes wrap JSON in ```json fences; take what's between the outer braces
    start, end = raw_reply.find("{"), raw_reply.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON in the reply")  # why: never put the reply in errors; it can quote the user's words
    try:
        reply = json.loads(raw_reply[start:end + 1])
    except json.JSONDecodeError as error:
        raise ValueError("bad JSON in the reply") from error
    try:
        return pick_known_ids(reply)
    except (TypeError, AttributeError) as error:
        # why: e.g. {"category": ["cut"]} or "danger": 5: an odd shape means "couldn't read", not a crash
        raise ValueError("odd JSON shape in the reply") from error


def pick_known_ids(reply: dict) -> Understood:
    """Keep only our own ids from the parsed reply, applying the 'only more careful' rule."""
    if not isinstance(reply, dict):
        reply = {}  # why: a list or a number tells us nothing; treat it like "couldn't tell"

    data = engine.load_content()
    danger_ids = {d.id for d in content.danger_checks()}
    bite_ids = {i.id for i in data.injuries.values() if "bitten" in i.categories}
    understood = Understood()
    if reply.get("category") in content.categories():
        understood.category = reply["category"]
    understood.danger = [d for d in reply.get("danger") or [] if d in danger_ids]
    if reply.get("bite") in bite_ids:
        understood.bite = reply["bite"]
        understood.category = "bitten"  # why: a named bite means the bitten category, whatever else it said
    # why: "other" is left out on purpose; we only skip the where screen when the text clearly names a place
    if reply.get("place") in content.places() and reply["place"] != "other":
        understood.place = reply["place"]
    part = reply.get("part")
    # why: a part only counts when it agrees with the place (a "knee" with place "arm" is a misread: drop it)
    if isinstance(part, str) and part in wording.PARTS and understood.place in (None, wording.PARTS[part]):
        understood.part = part
        understood.place = wording.PARTS[part]
        if reply.get("side") in wording.SIDES:
            understood.side = reply["side"]
    answers = reply.get("answers") or {}
    if isinstance(answers, dict) and understood.category:
        for question_id, value in answers.items():
            question = data.questions.get(question_id)
            if question is None or value not in (engine.YES, engine.NO):
                continue
            # why: e.g. the cut question "deep cut on the face?" must not count for a dog bite (it adds hospital points)
            if not fits_category(question_id, understood.category):
                continue
            # why: a gate question (e.g. "is it from the sun?") decides which warning signs get asked; their words
            # may answer it only when that opens more serious signs than it hides ("a hot silencer" = not the sun)
            if question_id in gate_questions() and not opens_more_than_it_hides(question_id, value, understood.category):
                continue
            # why: the person confirms a warning sign themselves; the model only moves it to the front
            if question.seriousness:
                if value == engine.YES:
                    understood.ask_first.append(question_id)
                continue
            understood.answers[question_id] = value
    return understood


def opens_more_than_it_hides(question_id: str, reply: str, category: str) -> bool:
    """True if this answer opens a warning sign (asked in this category) more serious than every one it hides.

    sun=no opens the big-burn and face-burn signs (6) and hides only the sunburn one (3): safe to take from
    their words, and shown on the danger page so a misread can be undone. sun=yes would hide the 6s, so it's
    still asked. cut_q=yes only opens, so it's taken too.
    """
    questions = engine.load_content().questions
    opened = [questions[q].seriousness for q in children(question_id, reply) if fits_category(q, category)]
    # why: a hidden question may itself be a gate for something worse, so count everything below it too
    hidden = [questions[q].seriousness for q in hidden_below(question_id, reply)]
    return max(opened, default=0) > max(hidden, default=0)


def children(question_id: str, reply: str | None) -> list[str]:
    """Questions asked only after this answer (reply None = after any answer)."""
    return [
        q.id for q in engine.load_content().questions.values()
        if q.only_if and q.only_if[0] == question_id and (reply is None or q.only_if[1] == reply)
    ]


def hidden_below(question_id: str, reply: str) -> set[str]:
    """Every question this answer stops from being asked, and every question that hangs off those."""
    other = [q for q in children(question_id, None) if q not in children(question_id, reply)]
    hidden: set[str] = set()
    while other:
        current = other.pop()
        if current not in hidden:
            hidden.add(current)
            other.extend(children(current, None))
    return hidden


def gate_questions() -> set[str]:
    """Questions that a warning sign's 'only if' depends on."""
    return {q.only_if[0] for q in engine.load_content().questions.values() if q.only_if}


def fits_category(question_id: str, category: str) -> bool:
    """True if the app would ask this question in this category, and it says something about one of its injuries."""
    data = engine.load_content()
    ask_in = data.questions[question_id].ask_in
    if ask_in and category not in ask_in:
        return False
    return any(
        data.cells.get((injury.id, question_id), "") for injury in data.injuries.values() if category in injury.categories
    )
