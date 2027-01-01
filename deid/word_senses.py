"""The person or the word? For a word that is part of a name this file already holds (F-02).

"James Brown" makes every capitalised "Brown" of the file his name until the text proves another meaning.
`another_meaning` is that proof, and nothing else leaves such a word as written without a question: the noun
it goes with ("Brown sputum", "Price list"), the verb it is ("Will recheck"), the thing it names after a
determiner ("the walker"), a named disease ("Baker cyst"), a heading or a field of colours ("Page:", "Race: White").
A noun outside these tables proves nothing ("Brown surgery Tuesday", "Brown stool sample") and is asked about.
`said_of_a_person` is the proof of the contrary: a state or an act only people have ("Brown resting", "Brown c/o").

A word with no such name in the file is judged by `deid/context.py` and never reaches this module.
"""

from __future__ import annotations

import re

from .context import (_AUXILIARIES, _CONTACT_BEFORE, _DETERMINERS, BASE_VERBS, FUNCTION_WORDS, _next, caps_line, person_before, sentence_start,
                      word_use)
from .eponyms import eponym_ranges

# Words that get into a name by a misread ("Patient Smith") and are hardly anybody's: judged as in any file.
_ROLES = frozenset("patient nurse doc care well chief".split())
_BODY = "head back neck foot hand arm leg"
_COLOURS = "brown green white black gray grey golden silver amber"

_VERBS = "|".join(sorted(BASE_VERBS | set("""
add adjust administer admit advance apply assess attempt await bear become begin benefit book cause collect complete confirm
coordinate cover defer deliver determine discharge discontinue document draw educate encourage ensure escalate evaluate
examine experience explore fill finish forward hydrate image improve include indicate inform initiate inject involve look
maintain manage mobilize need observe occur offer optimize order perform place pursue readdress reassess reconsider record
reduce reevaluate re-evaluate refill reflect reinforce relay remain remove renew reorder repeat replace represent request
reschedule restart resubmit retest revisit rotate rule set shower sign speak stabilize start submit supplement take taper test
titrate touch transfer transition treat trend trial try turn utilize verify wean withhold write""".split())))
# What follows makes it the patient's test, order or leave, in the short style of a chart: "Brown stool sample sent",
# "Green discharge home today". Then the noun before it says nothing of a colour.
_OF_A_PATIENT = (r"(?![ \t]+(?:cultures?|cx|samples?|specimens?|stud(?:y|ies)|tests?|testing|collection|output|softeners?|guaiac|gram|biops\w+|"
                 r"restriction|intake|balance|bolus|status|check|exam|screen\w*|loss|drug|dip|analysis|pending|sent|ordered|needed|negative|"
                 r"positive|pressure|sugar|glucose|home|to|today|tomorrow|tonight|plan\w*|summary|instructions?|orders?|papers?|paperwork|date|"
                 r"teaching|meds|medications?|in|by|per|delayed|held|when|criteria|goals?|ready|with|at|on[ \t]+\w*day|\w+day|clear|dark|loose|"
                 r"formed|burning|overload\w*|cultured|improv\w+|worse|better|resolved|down|up|\d+|from[ \t]+(?:the[ \t]+)?(?:hospital|floor|unit|"
                 r"rehab|facility|clinic|service|care|snf|ed|er|icu|pacu))\b)")
_COLOURED = (r"(?:(?:to|and|or|brown|green|white|black|gr[ae]y|yellow|red|orange|pink|tan|dark|watery|thick|thin|purulent|mucoid|frothy|tarry|"
             r"scaly|crusty|raised|flat|colou?red|tinged|stained|streaked)[ \t]+){0,3}"
             r"(?:sputum|phlegm|mucus|secretions?|discharge|drainage|exudate|stools?|emesis|vomit|urine|bile|fluid|rash(?:es)?|lesions?|"
             r"plaques?|patch(?:es)?|macules?|papules?|nodules?|moles?|nev(?:us|i)|spots|pigmentation|discolou?ration|eyes|hair|slough|eschar|"
             r"crusts?|crusting|scabs?|scales|material|coating|film|debris|streaks?)\b" + _OF_A_PATIENT
             + r"|(?:colou?red|tinged|stained|streaked|discolou?red)\b|in[ \t]+(?:colou?r|appearance)\b")

# What the word goes with when it describes or does something. A writer gives it a capital only at the start of a
# sentence, so it is read nowhere else.
_SAID_OR_DONE = {
    _COLOURS: _COLOURED,
    "white": r"blood[ \t]+(?:cells?|count)|cells?|count|matter|coat",
    "white black": r"(?:fe)?males?|m[ae]n|wom[ae]n|race|or[ \t]+(?:african|caucasian)",
    "gray grey": r"matter|zone",
    "silver": r"nitrate|sulfadiazine|alginate",
    "golden": r"hour|yellow",
    "rusty": r"sputum|nails?|colou?red",
    "young": r"adults?(?![ \t]+(?:daughter|son|child))|m[ae]n|wom[ae]n|(?:fe)?males?|child(?:ren)?|persons?|people|lady|girls?|boys?|athletes?|age(?![ \t]+\d)|onset",
    "long": r"history|hx|term|standing|acting|time|course|discussion|conversation|distances?|stay|segment|(?:qt|axis)|"
            r"hospital(?:ization)?[ \t]+(?:course|stay)|(?:leg|arm)[ \t]+(?:cast|splint|brace)",
    "short": r"of[ \t]+breath|term|acting|course|stay|segment|interval|stature|distances?|time|period|bowel|(?:leg|arm)[ \t]+(?:cast|splint|brace)",
    "small": r"bowel|amounts?|area|effusions?|lesions?|volumes?|meals?|cell|vessels?|fiber|bore|bites|sips|(?:pleural|pericardial)[ \t]+effusion|"
             r"hematoma|nodules?|abrasion|laceration|(?:hiatal|umbilical)[ \t]+hernia",
    "little": r"change|improvement|interest|evidence|benefit|relief|effect|progress|response|finger|toe|to[ \t]+no",
    "strong": r"pulses|family[ \t]+history|history|odou?r|smell|suspicion|evidence|recommendation|support|(?:radial|pedal|peripheral)[ \t]+pulses?",
    "good": r"effort|appetite|response|effect|control|tone|turgor|strength|range[ \t]+of[ \t]+motion|rom|air[ \t]+(?:entry|movement|exchange)|"
            r"aeration|hygiene|spirits|understanding|compliance|adherence|tolerance|progress|prognosis|rapport|eye[ \t]+contact|insight|"
            r"judge?ment|balance|perfusion|cap(?:illary)?[ \t]+refill|hemostasis|relief|historian|candidate|pulses|morning|afternoon|"
            r"(?:pain|glycemic|bp)[ \t]+(?:control|relief)|(?:oral|po)[ \t]+intake|(?:family|social)[ \t]+support",
    "best": r"practices?|corrected|interests?|response|regards|option|way|time|approach|motor|verbal",
    "early": r"satiety|ambulation|onset|morning|stages?|signs?|mobili[sz]ation|detection|intervention|menopause|pregnancy|repolari[sz]ation|in[ \t]+the[ \t]+(?:day|week|month|year|morning|course)",
    "major": r"depress(?:ion|ive)|trauma|bleeding|complications?|stressors?|changes?|events?|vessels?|adverse|neurocognitive",
    "free": r"t3|t4|thyroxine|testosterone|air(?![ \t]+hunger)|fluid|water|flap|of",
    "light": r"touch|activity|duty|exercise|meals?|headed\w*|sensitivity|chains?|housekeeping|green|brown|yellow",
    "frank": r"blood|pus|hematuria|hemoptysis|discussion|rupture|breech",
    "will may": r"(?:we|i|you|s?he|it|they|there|this|the|pt|patient)\b|(?:(?:not|also|then|now|still|likely|[a-z]{3,}ly)[ \t]+){0,2}(?:(?:" + _VERBS + r")\b|(?:d/c|f/u|r/o)(?![\w'’]))(?![ \t]+(?:pending|planned|held|delayed|ordered|poor)\b)",
    "mark": r"the|sites?|areas?|borders?|edges|location|tender[ \t]+(?:joints?|points?|areas?|spots?)",
    "bill": r"(?:to[ \t]+)?(?:medicare|medicaid|insurance|secondary|primary|guarantor)|for[ \t]+(?:services|the[ \t]+(?:visit|procedure)|99\d{3})|submitted|code",
    "drew": r"(?:blood|labs?)(?![ \t]+(?:pressure|sugar|glucose|drawn|given|thinners?|pending|reviewed|normal|stable|show|were|are)\b)|(?:cbc|cmp|bmp)(?![ \t]+(?:pending|reviewed|normal|stable)\b)",
    "chase": r"(?:(?:up|down)[ \t]+(?:on[ \t]+)?(?:the[ \t]+)?)?(?:(?:outstanding|pathology|path|biopsy|lab|imaging|culture|old|outside)[ \t]+)*(?:results?|records?)(?![ \t]+(?:pending|back|reviewed|normal|given|requested|were|are)\b)",
    "hope": r"that|you|this(?![ \t]+(?:am|pm|morning|afternoon|evening|week))",
    "pat": r"dry",
    "don": r"gloves|gowns?|ppe|masks?|sterile|and[ \t]+doff",
    "grant": r"access[ \t]+to|permission|funded|funding|number|application",
    "march": r"fractures?",
    "said": r"s?he|they|that|it",
    _BODY: r"pain|injur(?:y|ies)|ct|mri|x-?rays?|trauma|ache|lac\w*|wounds?|swelling|surgery|spasms?|brace|hygiene|washing|"
                                        r"grip|strength|numbness|weakness|tremors?|fractures?|cramps?|edema|circumference|elevated|and[ \t]+neck|supple|"
                                        r"normocephalic|atraumatic|drop|ulcers?",
    "back": r"to[ \t]+(?:baseline|normal|work|school)",
    "day": r"\d+|of|program|shift|hospital|one|two|three|before|after",
    "night": r"sweats?|shift|time|terrors?|splint|lights?|before",
}
# Fixed terms: written with a capital in the middle of a sentence too.
_TERMS = {
    "price": r"lists?|quotes?|range|estimate|increase|transparency",
    "rice": r"cereal|water|milk|and[ \t]+beans",
    "king": r"sized?(?![ \t]+\d)|airway",
    "hill": r"climb(?:s|ing)?|sachs",
    "wood": r"lamp|stove|chips?|dust|floors?|smoke|burning|working",
    "stone": r"clearance|analysis|burden|passage|removal|formation|former|fragments?|composition|protocol|extraction|disease|retrieval",
    "bell": r"palsy|curve|jar|within[ \t]+reach",
    "lane": r"closures?|changes?",
    "hall": r"bathroom|light|pass",
    "case": r"manage(?:r|rs|ment)|mgmt|mgr|workers?|conference|report|presentation|number|series|load|discussed[ \t]+with|reviewed[ \t]+(?:with|by)",
    "cook": r"county|catheter|stent|balloon|thoroughly",
    "page": r"break|numbers?|the|on-?call|provider|team|if",
    "walker": r"used[ \t]+(?:for|to|at|by|in|during|when|as)|height(?![ \t]+\d)|tray|basket|tips?|with[ \t]+(?:seat|wheels|basket|platform)|"
              r"for[ \t]+(?:ambulation|mobility|support|balance|safety|stability)(?![ \t]+(?:eval\w*|training|assessment|screen\w*|consult|clinic)\b)",
    "foster": r"care(?![ \t]+(?:plan|conference|team|coordinat\w+|manage\w+)\b)|placement|agency",
    "van": r"transport\w*|driver|ride|service|lift",
    "gene": r"panels?|test(?:s|ing)?|therapy|mutations?|expression|variants?|sequencing|deletion|analysis",
    "art": r"therap(?:y|ist)|line|class(?:es)?|supplies",
    "rod": r"placement|removal|fixation|fracture",
    "rose": r"bengal|spots|hips",
    "faith": r"community|leader|tradition|healer",
    "grace": r"period",
    "dawn": r"phenomenon",
    "summer winter": r"camp|months|break|vacation|of[ \t]+\d{4}",
    "miles": r"per[ \t]+(?:day|week)|away|a[ \t]+day",
    "field": r"trip|cuts?|defects?|testing|block",
    "west north south east": r"wing|side|unit|tower|campus|entrance|building",
}


def _rows(table: dict[str, str]) -> dict[str, re.Pattern]:
    """One pattern for each word, of every row it stands in."""
    nouns: dict[str, list[str]] = {}
    for words, goes_with in table.items():
        for word in words.split():
            nouns.setdefault(word, []).append(goes_with)
    return {word: re.compile(r"(?i)[ \t]{1,2}(?:" + "|".join(rows) + r")(?![\w-])") for word, rows in nouns.items()}


_GOES_WITH, _TERM = _rows(_SAID_OR_DONE), _rows(_TERMS)
_THINGS = frozenset(_TERM) - frozenset("gene art faith grace dawn rose summer winter".split()) | frozenset(_BODY.split()) | {"will", "day", "night"}
_WORD_BEFORE = re.compile(r"([^\W\d_]+)[ \t]+$")
_INITIAL_BEFORE = re.compile(r"(?<![^\W_])[^\W\d_a-z]\.[ \t]?$")                # "J. Brown"
_A_NUMBER = re.compile(r"[ \t]*[#$€£]?[ \t]?\d+(?!\d|[ \t-]*(?:y|m/|f/))")             # "Page: 2", "Price: $20", never "Case: 54 yo"
_COLOUR_FIELD = re.compile(r"(?i)\b(?:race|ethnicity|colou?r)[ \t]*[:=][ \t]*$")

# A state or an act that only people have, right after the name or after "is", "was", "remains", "appears".
_LINK = r"(?:(?:is|was|has[ \t]+been|remains|remained|appears|appeared|seems|looks|now|currently|still|again|more|very|not|sitting|lying)[ \t]+){0,3}"
_PERSON_STATE = re.compile(
    r"(?i)[ \t]{1,2}(?:c/o|s/p|a&o|a+ox?[ \t]?[1-4]|npo|" + _LINK + r"(?:"
    r"resting|sleeping(?![ \t]+(?:pills?|bag|aids?|med\w*))|sitting|lying|standing|ambulating|walking(?![ \t]+(?:boots?|shoes|stick|cast|aids?|program))|"
    r"talking|crying|smiling|refusing|complaining|requesting|reporting|denying|endorsing|feeling|tolerating|vomiting|voiding|snoring|moaning|"
    r"cooperating|participating|visiting|asleep|awake|alert|oriented|arousable|drowsy|lethargic|somnolent|sedated|obtunded|unresponsive|confused|"
    r"agitated|anxious|calm|cooperative|combative|tearful|restless|comfortable|uncomfortable|nauseous|nauseated|diaphoretic|febrile|afebrile|hungry|"
    r"thirsty|tired|fatigued|incontinent|bedbound|hospitalized|ambulatory|vomited|coughed|slept|ate|voided|admitted|readmitted|discharged|"
    r"intubated|extubated|counsel(?:l)?ed|consented|medicated|repositioned|examined|in[ \t]+(?:bed|nad|no[ \t]+(?:acute[ \t]+)?distress)|on[ \t]+(?:ra|room[ \t]+air)"
    r"))(?![\w/-])")


def said_of_a_person(text: str, end: int) -> bool:
    """
    Whether the words after a known name say what only a person is or does.

    Args:
        text (str): The text.
        end (int): The end of the name in it.

    Returns:
        bool: True for "Brown resting in bed", "Brown c/o pain" and "Brown is now alert"; False when nothing is proven.
    """
    return _PERSON_STATE.match(text, end) is not None


def another_meaning(text: str, start: int, end: int) -> bool:
    """
    Whether the text proves that a part of a known name is an ordinary word here.

    Args:
        text (str): The text.
        start (int): The start of the word, which is written with a capital.
        end (int): Its end.

    Returns:
        bool: True for "Brown sputum", "a Walker", "Will recheck labs" and "Race: White"; False whenever it can be the
            person: the caller then replaces it or asks.
    """
    word, before = text[start:end].lower(), text[max(0, start - 30):start]
    if word in _ROLES:
        return word_use(text, start, end)
    if _INITIAL_BEFORE.search(before) or person_before(text, start, end):
        return False                                     # "J. Brown", "spoke with Brown"
    if re.match(r"-[a-z]", text[end:end + 2]):
        return True                                      # "Brown-tinged", "Faith-based"
    if text[end:end + 1] == ":":
        return word in _BODY.split() and not said_of_a_person(text, end + 1) or word in _THINGS and _A_NUMBER.match(text, end + 1) is not None
    if word in _COLOURS.split() and _COLOUR_FIELD.search(before):
        return True
    caps, opens = caps_line(text, start), sentence_start(text, start)
    determined = _determined(before)
    if (term := _TERM.get(word)) and term.match(text, end) and (caps or opens or not _CONTACT_BEFORE.search(before)):
        return True                                      # "told Foster placement is pending": whom?
    if (caps or opens or determined) and (goes := _GOES_WITH.get(word)) and goes.match(text, end) and not (
            word in ("will", "may") and not caps and not re.match(r"[ \t]+[a-z]", text[end:end + 3])):
        return True                                      # "Will recheck", never "Will Page"
    if determined and word in _THINGS and _nothing_it_owns(text, end):
        return True
    low = max(0, start - 60)
    return any(a + low <= start and end <= b + low for a, b in eponym_ranges(text[low:end + 60]))


def _determined(before: str) -> bool:
    """Whether a determiner stands before the word. A capital "A" inside a sentence is an initial ("per A Brown")."""
    previous = _WORD_BEFORE.search(before)
    if previous is None or previous.group(1).lower() not in _DETERMINERS:
        return False
    return previous.group(1) != "A" or sentence_start(before, previous.start())


def _nothing_it_owns(text: str, end: int) -> bool:
    """The phrase ends with the word: "the Walker was", "a Case of", never "the Walker family" or "the Walker's son"."""
    if text[end:end + 1] in ("'", "’"):
        return False
    following = _next(text, end)
    return following is None or following.group().lower() in FUNCTION_WORDS | _AUXILIARIES
