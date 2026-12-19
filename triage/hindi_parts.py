"""Hand-written Hindi for the sentences that name a body part ("Is your ankle swollen?").

why: Hindi is looked up by whole English sentence, so each part needs its own sentence. When the model
translated them one by one it got parts wrong ("calf" became a baby cow, "toe" became "finger") and
dropped the "crack" from the crack question. Here each part's Hindi word and gender is written once and
the sentences are built from templates, so all of them agree and none are guessed.
"""

from triage import content, engine
from triage.wording import PART_PLACEHOLDER, PARTS, SIDES, Speaker, part_phrase, person

# part -> (Hindi noun, its form before को/पर/के, feminine?)
PART_WORDS = {
    "ankle": ("टखना", "टखने", False),
    "knee": ("घुटना", "घुटने", False),
    "foot": ("पैर", "पैर", False),
    "toe": ("पैर की उंगली", "पैर की उंगली", True),
    "heel": ("एड़ी", "एड़ी", True),
    "thigh": ("जांघ", "जांघ", True),
    "leg": ("टांग", "टांग", True),
    "wrist": ("कलाई", "कलाई", True),
    "elbow": ("कोहनी", "कोहनी", True),
    "hand": ("हाथ", "हाथ", False),
    "finger": ("उंगली", "उंगली", True),
    "thumb": ("अंगूठा", "अंगूठे", False),
    "shoulder": ("कंधा", "कंधे", False),
    "arm": ("बांह", "बांह", True),
}
ANY_OTHER_HI = "या कोई और हाथ या पैर"
SIDE_WORDS = {"left": ("बायां", "बाएं", "बाईं"), "right": ("दायां", "दाएं", "दाईं")}  # masc, masc before को, fem


def ending(feminine: bool, masculine: str, female: str) -> str:
    return female if feminine else masculine


def words(you: bool, part: str, side: str = "") -> tuple[str, str, bool]:
    """('आपका बायां टखना', 'आपके बाएं टखने', feminine?): the part as subject, and before को/पर/के."""
    noun, before, feminine = PART_WORDS[part]
    masc_side, masc_before, fem_side = SIDE_WORDS.get(side, ("", "", ""))
    owner = ("आपकी" if you else "उनकी") if feminine else ("आपका" if you else "उनका")
    owner_before = ("आपकी" if you else "उनकी") if feminine else ("आपके" if you else "उनके")
    side_word = fem_side if feminine else masc_side
    side_before = fem_side if feminine else masc_before
    if part == "toe":
        # why: in "पैर की उंगली" the owner word agrees with पैर: "आपके पैर की उंगली"
        owner = owner_before = "आपके" if you else "उनके"
        side_word = side_before = masc_before
    plain = " ".join(word for word in (owner, side_word, noun) if word)
    oblique = " ".join(word for word in (owner_before, side_before, before) if word)
    return plain, oblique, feminine


def sentence_templates() -> dict[str, object]:
    """English text with a {part|...} slot -> a function (you, part) that gives its Hindi."""
    data = engine.load_content()
    by_id = {q.id: q.text for q in data.questions.values()}
    danger = {c.id: c.text for c in content.danger_checks()}

    # why: crack and bone ADD the part ("your ankle, or any other arm or leg"); the verb then agrees with
    # the nearest one, हाथ या पैर, so it's masculine
    def crack(you, part):
        plain, _, _ = words(you, part)
        return f"क्या चोट लगते समय चटकने की आवाज़ आई, या क्या {plain} {ANY_OTHER_HI} अब नीला, स्लेटी, ठंडा या सुन्न है?"

    def bad_limb(you, part):
        _, oblique, _ = words(you, part)
        return f"क्या {oblique} को हिलाना या उस पर वज़न डालना बहुत दर्दनाक है, या सूजन बड़ी है और बढ़ रही है?"

    def twisted(you, part):
        plain, _, fem = words(you, part)
        return f"क्या {plain} गलत तरफ़ {ending(fem, 'मुड़ा', 'मुड़ी')}, या {ending(fem, 'सूज गया', 'सूज गई')} है?"

    def patch(you, part):
        _, oblique, _ = words(you, part)
        return f"क्या {oblique} पर नीला, बैंगनी या काला निशान है?"

    def bone(you, part):
        plain, _, _ = words(you, part)
        return f"क्या कोई हड्डी त्वचा से बाहर निकल रही है, या क्या {plain} {ANY_OTHER_HI} गलत तरफ़ मुड़ा हुआ दिखता है?"

    def rest(you, part):
        _, oblique, _ = words(you, part)
        return f"{own(oblique, you)} को आराम दें, और कोशिश करें कि उस पर वज़न न डालें।"

    return {
        by_id["crack"]: crack, by_id["bad_limb"]: bad_limb, by_id["twisted"]: twisted,
        by_id["dark_skin_patch"]: patch, danger["bone"]: bone, rest_step(): rest,
    }


def rest_step() -> str:
    """The sprain step "Rest {part|it}, ..." as steps.csv writes it today."""
    return next(step for step in content.advice()["sprain_care"].do if step.startswith("Rest {part|"))


def own(oblique: str, you: bool) -> str:
    """In a "do this" step for yourself Hindi says अपने/अपनी, not आपके/आपकी ("अपने टखने को आराम दें")."""
    if not you:
        return oblique
    return oblique.replace("आपके", "अपने", 1).replace("आपकी", "अपनी", 1)


RAISE_EN = "Raise {part|the hurt part} if you can."
RAISE_HI = "घायल हिस्से"  # in the Hindi of the plain sentence: "घायल हिस्से को ऊपर उठाएं"


def texts_with_a_part() -> list[str]:
    """Every English text that has a {part|...} slot."""
    data = engine.load_content()
    texts = [q.text for q in data.questions.values()]
    texts += [text for c in content.danger_checks() for text in (c.text, c.while_waiting)]
    texts += [step for advice in content.advice().values() for step in (*advice.do, *advice.dont)]
    return sorted({text for text in texts if PART_PLACEHOLDER.search(text)})


def translations(catalog: dict[str, str]) -> dict[str, str]:
    """English sentence -> Hindi, for every part, side and you/they. Uses catalog for the plain versions."""
    found: dict[str, str] = {}
    templates = sentence_templates()
    for text in texts_with_a_part():
        for part in PARTS:
            for you in (True, False):
                english = person(text, Speaker(you, part))
                if text in templates:
                    found[english] = templates[text](you, part)
                elif RAISE_EN in text:
                    # why: the "raise it" steps are longer sentences; only their last part changes
                    plain_hi = catalog.get(person(text, Speaker(you, "")))
                    if plain_hi and RAISE_HI in plain_hi:
                        found[english] = plain_hi.replace(RAISE_HI, own(words(you, part)[1], you))
    for part in PARTS:
        for side in ("", *SIDES):
            for you in (True, False):
                found[f"Most likely, for {part_phrase(you, part, side)}"] = f"सबसे ज़्यादा संभावना, {words(you, part, side)[1]} के लिए"
            for category in content.WHERE_CATEGORIES:
                label = content.categories()[category].label
                label_hi = catalog.get(label)
                if label_hi:
                    noun, _, fem = PART_WORDS[part]
                    masc_side, masc_before, fem_side = SIDE_WORDS.get(side, ("", "", ""))
                    # why: in "पैर की उंगली" the side agrees with पैर: "बाएं पैर की उंगली"
                    side_hi = masc_before if part == "toe" else fem_side if fem else masc_side
                    english = f"{label}, {' '.join(word for word in (side, part) if word)}"
                    found[english] = f"{label_hi}, {' '.join(word for word in (side_hi, noun) if word)}"
    return found
