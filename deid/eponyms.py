"""Signs, operations, instruments and scales named after people: "Hickman line", "Calot's triangle",
"Hawkins-Kennedy positive" (2026-12-22).

`eponym_ranges` finds them by the words around them, because these words are surnames and towns too: a word of
the list is proven to be an eponym only with a noun that no person has ("Kelly clamp", "Clark level") or a finding
("Speed's negative"). With a looser noun or predicate ("Hartmann line", "McKeown seen") it is doubtful, and the
reviewer is asked. A title before the word, or a given name, makes it a person.
`deid/precision.py` keeps its own rules for the diseases and signs of D-43 (`EPONYMS`).
"""

from __future__ import annotations

import re

from .context import FUNCTION_WORDS, PERSON_VERBS, caps_line
from .vocabulary import GENERIC_WORDS

# Diseases, signs, scales and tests; used on their own by deid/precision.py (D-43).
EPONYMS = {
    "parkinson", "alzheimer", "crohn", "hashimoto", "raynaud", "sjogren", "sjögren", "behcet", "behçet",
    "still", "felty", "heberden", "bouchard", "wilson", "bell", "huntington", "graves", "addison",
    "cushing", "hodgkin", "kawasaki", "lyme", "paget", "marfan", "reiter", "tourette", "guillain",
    "barre", "barré", "meniere", "ménière", "wegener", "takayasu", "kaposi", "gehrig", "down",
    "babinski", "kernig", "brudzinski", "apgar", "romberg", "tinel", "phalen", "finkelstein", "lachman",
    "mcmurray", "spurling", "trendelenburg", "rovsing", "chvostek", "trousseau", "hoffmann", "hoffman",
    "gower", "gowers", "valsalva", "heimlich", "kussmaul", "cheyne", "stokes", "korotkoff", "ranson",
    "gleason", "breslow", "killip", "mallampati", "braden", "centor", "glasgow", "homans", "murphy",
    "mcburney", "baker", "bartholin", "barrett", "brown-sequard", "buerger", "charcot", "colles",
    "dupuytren", "ehlers", "danlos", "epstein", "fallot", "gaucher", "hirschsprung", "horner", "kaplan",
    "klinefelter", "korsakoff", "wernicke", "legg", "perthes", "osgood", "schlatter", "peyronie",
    "pott", "prinzmetal", "tay", "sachs", "turner", "von willebrand", "willebrand", "whipple", "wolff",
    "zollinger", "ellison", "cullen", "grey turner", "virchow", "trousseau", "dressler", "kehr",
    "mcardle", "pompe", "fabry", "niemann", "pick", "lewy", "creutzfeldt", "jakob", "duchenne",
    "becker", "lou", "allen", "weber", "rinne", "schober", "patrick", "faber", "thompson", "ortolani",
    "barlow", "galeazzi", "durkan", "adson", "roos", "hawkins", "neer", "yergason", "speed", "jobe",
    "hoover", "brugada", "mobitz", "wenckebach", "kerley", "levine", "pemberton", "nikolsky", "auspitz",
    "koebner", "darier", "gottron", "janeway", "osler", "roth", "beck", "quincke", "duroziez",
    "corrigan", "austin", "flint", "graham", "steell", "carey", "coombs", "papanicolaou", "gram",
    "ziehl", "neelsen", "wright", "giemsa", "westergren", "friedewald", "cockcroft", "gault", "mdrd",
    "child", "pugh", "meld", "wells", "geneva", "perc", "curb", "chads", "vasc", "hasbled", "timi",
    "grace", "heart", "nyha", "ecog", "karnofsky", "moca", "mmse", "phq", "gad", "audit", "cage",
    "reed-sternberg", "sternberg", "hunter", "bishop", "fisher", "dawn", "rose",
}
# More of them: instruments, operations, anatomy, scales, stains.
MORE_EPONYMS = frozenset("""
hartmann hartman hasson scarpa kerley fleischner jackson-pratt jackson pratt haglund ballard bishop dix-hallpike hallpike epley calot
morison treitz ivor pfannenstiel gerota hesselbach kocher roux nissen toupet dor lichtenstein shouldice bassini mcvay lewis mckeown bookwalter
balfour debakey kelly allis weitlaner foley bovie penrose mayo yankauer hickman broviac groshong swan-ganz swan ganz hill-sachs
bankart schmorl modic hounsfield bosniak kellgren-lawrence kellgren lawrence nottingham fuhrman clark hurthle hürthle bethesda masson
congo grocott gomori berg hawkins-kennedy norton morse tinetti barthel katz lawton rankin hunt hess spetzler
salter-harris salter harris garden gustilo lauge-hansen weber pauwels rockall blatchford glasgow-blatchford forrest rutgeerts
truelove witts harvey-bradshaw duke jones light mcdonald amsel nugent rotterdam beers framingham epworth berlin edinburgh
vanderbilt conners hamilton snellen ishihara goldmann humphrey schirmer jaeger tanner denver bayley balthazar todani
bismuth strasberg clavien-dindo clavien dindo charlson aldrete ramsay richmond wong-baker wong lund-mackay hinchey hoyer
geri broda heberden waddell bragard ober thomas hoover mcconnell apley noble pivot kleiger drawer yocum gerber empty
wolff-parkinson-white parkinson-white reed-sternberg cheyne-stokes schmitt-thompson guillain-barré guillain-barre lewy lynch li-fraumeni fraumeni peutz-jeghers
stevens-johnson henoch-schönlein henoch-schonlein churg-strauss legg-calvé-perthes osgood-schlatter ehlers-danlos budd-chiari chiari arnold-chiari
charcot charcot-marie-tooth prader-willi willi angelman turcot gardner cowden muir-torre fanconi bartter gitelman liddle conn sheehan
meigs mallory-weiss mallory weiss boerhaave zenker schatzki plummer-vinson dieulafoy cameron curling cushing ogilvie wernicke-korsakoff
todd spitz holter morrow mayfield kienböck kienbock köhler freiberg sever scheuermann blount pott de-quervain quervain dercum
kirschner steinmann schanz ilizarov harrington lachman kleinert bunnell kessler krackow mcindoe thiersch limberg burow
z-plasty billroth finney heineke-mikulicz mikulicz puestow frey beger child's kasai ladd ramstedt pyloromyotomy heller
blalock-taussig fontan glenn rastelli ross bentall maze cox-maze senning mustard norwood
silverman andersen dubowitz moro babinski galant ortolani barlow stensen wharton cowper skene littre brunner peyer
langerhans malpighi bowman henle purkinje willis monro magendie luschka sylvius rolando broca brodmann heschl
eustachian fallopian haversian meckel's meckel wharton's cooper poupart nuck douglas bartholin-skene retzius santorini wirsung vater oddi
quant-feron cobb angle risser reimers insall caton-deschamps mirels hardinge smith-petersen watson-jones henry moberg
coude coudé sengstaken blakemore minnesota dobhoff dobbhoff salem ewald malecot cope tenckhoff quinton shiley bivona passy-muir ambu
mcgill magill macintosh miller guedel bougie seldinger allen valsalva müller mueller crede credé leopold mcroberts rubin zavanelli
posey lambl shafer weiss amsler cordis sylvian rolandic brodsky hertel binswanger virchow-robin schwalbe descemet haab kayser-fleischer kayser fleischer koeppe lisch brushfield bitot lasègue lasegue kernohan garre brodie codman pellegrini-stieda segond hoffa sinding-larsen panner preiser barton monteggia essex-lopresti maisonneuve lisfranc chopart ledderhose notta kanavel elson froment wartenberg ludington beighton villefranche ghent simon-broome murdoch-steinberg larsen genant ahlback outerbridge schatzker gartland milch danis-weber herbert frykman melone kerrison penfield cobb leksell adson gelpi balfour deaver richardson army-navy babcock metzenbaum potts satinsky cottle frazier hegar pratt sims auvard bakri carpentier starr-edwards bjork-shiley amplatzer watchman impella blalock waterston damus-kaye-stansel jatene konno morrow alfieri dorv nuss ravitch heller-dor collis belsey ivor-lewis merendino longmire puestow duval bloom-richardson bloom scarff allred magee gomori-trichrome warthin-starry von-kossa kossa wright-giemsa fite steiner alcian hertel krimsky maddox worth titmus lea hrr farnsworth amsler mauriceau simpson kielland piper kiwi bakri b-lynch shirodkar wittmann friedman
""".split())
# Of these, the ones that are also everyday names ("Kelly", "Thomas", "Harris"): only a noun that a person
# cannot have ("Kelly clamp", "Clark level") makes them an eponym, never "Kelly foot pain".
EVERYDAY_EPONYMS = frozenset("""
allen austin gail baker barton barlow becker bell bennett bloom frazier duval worth larsen berg bishop bowman cameron carey child clark cobb colles cooper cox dawn denver dor
douglas duke fisher foley forrest garden gardner geneva gerber glenn grace graham hamilton harrington harris hawkins heller henry hess hoover
hunt hunter jackson jones katz kelly kocher lawrence lewis light lynch marshall mason mayo miller moro morse mueller murphy
noble norton norwood owen patrick pick piper potter ramsay reed roos rose ross roth salter scott sheehan simpson speed stokes tanner
thomas thompson todd turner warren weber wells wharton willis wilson witts wong wright
barrett beck berlin conn cope cushing ewald finney frey hartman hoffman hoffmann huntington jaeger kaplan kessler levine liddle mcconnell mcdonald
mcgill mcvay moberg morrow nugent osgood osler posey pratt rankin richmond rubin salem sever shafer silverman tay truelove vater weiss whipple
""".split())
_STRICT_NOUNS = (r"(?:sump|clamps?|forceps|scissors|retractors?|catheters?|cath|drains?|tube|boot|splint|collar|dressing|speculum|"
                 r"signs?|criteria|procedure|operation|maneuver|manoeuvre|position|incision|ligaments?|pouch|duct|gland|glands|canal|"
                 r"scores?|model|scale|index|classification|class|grades?|levels?|syndrome|disease|palsy|cysts?|law|triad|rule|"
                 r"stain|agar|angle|tumou?r|blade|shunt|nodes?|esophagectomy|excision|bypass)")
STRICT_NOUN = re.compile(r"(?i)" + _STRICT_NOUNS + r"\b")
# Nouns an instrument, operation, part of the body, scale or finding is named with: "Hickman line".
EPONYM_NOUNS = (
    r"(?:line|lines|drains?|catheters?|cath|tube|tubes|retractors?|forceps|clamps?|scissors|trocars?|needles?|sutures?|"
    r"stitch|staples?|cautery|electrocautery|suction|lift|lifts|boot|boots|collar|splint|cast|brace|dressing|hose|stockings|bag|mask|"
    r"stain|staining|stains|agar|"
    r"triangle|pouch|fascia|ligaments?|tendon|tubercle|canal|space|recess|plexus|ganglion|artery|vein|arch|body|bodies|angle|"
    r"incision|approach|position|maneuver|manoeuvre|manipulation|procedure|operation|repair|bypass|anastomosis|fundoplication|"
    r"esophagectomy|gastrectomy|gastrojejunostomy|gastric|osteotomy|fusion|flap|graft|valve|stent|shunt|filter|screws?|nail|plate|wires?|pins?|"
    r"scores?|scales?|index|criteria|grades?|class|classification|category|categories|stages?|staging|levels?|types?|system|"
    r"test|testing|tests|sign|signs|reflex|equation|formula|curve|units?|thickness|cells?|bodies|corpuscles?|inclusions?|"
    r"lesions?|deformity|nodes?|nodules?|fractures?|foot|joint|spots?|rings?|webs?|tears?|ulcers?|hernia|diverticulum|fistula|cysts?|"
    r"b lines|changes?|syndrome|disease|dementia|phenomenon|palsy|paralysis|esophagus|gland|glands|crisis|"
    r"tremor|chorea|ataxia|neuropathy|lymphoma|sarcoma|carcinoma|tumou?r|thyroiditis|purpura|contracture|"
    r"rongeurs?|elevators?|dissectors?|speculum|table|frame|measurements?|fissures?|spaces?|valves?|tonsils?|trait|variant|naming|prep|"
    r"network|excrescences?|myectomy|monitor|monitoring|headrest|holder|nevus|naevus|nevi|exophthalmometry|sclerosis|grid|alarm|vest|belt|habitus|plates|tonometry|laryngoscope|syndromes|"
    r"scan|studies|study|questionnaire|assessment|inventory|chart|screen|screening)")
# What is said of a sign, a test or an instrument and hardly of a person named without a title.
EPONYM_PREDICATE = (
    r"(?:positive|negative|pos|neg|not seen|not present|seen|on cxr|on ct|on exam|equivocal|absent|present bilaterally|downgoing|upgoing|\+|\(\+\)|\(-\)|"
    r"placed|inserted|removed|discontinued|d/c'?d|in place|in situ|intact|patent|draining|exchanged|flushed|clamped|"
    r"wnl|normal|abnormal|elicited|unremarkable|deferred|was (?:placed|removed|inserted|used|negative|positive|exchanged)|"
    r"\d{1,3}(?:[/.]\d{1,3})?\+?(?![\d/-])|[IVX]{1,4}\b)")


# -- finding them ---------------------------------------------------------------------------------------------------
# Known without a noun: nobody is called these today.
STANDALONE = frozenset("""
bovie broviac groshong yankauer pfannenstiel trendelenburg weitlaner jackson-pratt swan-ganz roux-en-y dix-hallpike
hallpike kellgren-lawrence hawkins-kennedy glasgow-blatchford lund-mackay dobhoff dobbhoff steri-strip
clavien-dindo salter-harris wong-baker port-a-cath sengstaken-blakemore tenckhoff billroth reed-sternberg coudé guillain-barré
snellen li-fraumeni tinel babinski mallampati chvostek brudzinski kernig
""".split())
# Instruments and signs whose name is a rare surname: without a noun they are asked about, and an instrument's
# own noun ("Hickman line", "Hoyer lift") is proof.
_RARE = frozenset("""
hickman penrose hasson hoyer steinmann kirschner romberg schirmer goldmann cordis kerley mirels risser homans homan spurling lachman mcmurray finkelstein phalen
""".split())
STANDALONE |= frozenset(name for name in EPONYMS | MORE_EPONYMS if "-" in name and "'" not in name)      # "Cheyne-Stokes"
_ALL = EPONYMS | MORE_EPONYMS | EVERYDAY_EPONYMS | STANDALONE
_WORD = re.compile(r"(?<![\w'’-])[^\W\d_a-z][^\W\d_]*(?:['’-][^\W\d_]+)*['’]?")
_JOINER = re.compile(r"(?:[ \t]+|[ \t]*/[ \t]*|[ \t]*,[ \t]*|[ \t]+(?:and|or|&)[ \t]+|-)", re.I)
_BETWEEN = (r"(?:[ \t]+(?:coma|type|modified|total|open|closed|anterior|posterior|left|right|bilateral|self-retaining|postnatal|"
            r"[A-Z]|[IVX]{1,4}))?")
_NOUN_AFTER = re.compile(r"(?i)" + _BETWEEN + r"[ \t]*[ \t-]" + EPONYM_NOUNS + r"(?:[ \t-]" + EPONYM_NOUNS + r"){0,2}\b")
_STRICT_AFTER = re.compile(r"(?i)" + _BETWEEN + r"[ \t]+" + _STRICT_NOUNS + r"\b")
_SAID_AFTER = re.compile(r"(?i)[ \t]*[:=]?[ \t]+(?:is[ \t]+|test[ \t]+)?" + EPONYM_PREDICATE)
_FOUND_AFTER = re.compile(r"(?i)[ \t]+(?:test[ \t]+)?(?:positive|negative|pos|neg|nl|wnl|equivocal|downgoing|upgoing|lateraliz\w+)\b")          # "Speed's neg"
_BOTH_SIDES = re.compile(r"(?i)[ \t]+(?:positive|negative|pos|neg)[ \t]+(?:bilaterally|bilat|b/l|on the (?:left|right)|on (?:left|right)|left|right|r|l)\b")      # "Hoffmann neg bilaterally"
_ACTS = re.compile(r"(?i)[ \t]+(?:" + "|".join(sorted(PERSON_VERBS - {"noted", "used", "started", "stopped", "ordered", "moved", "needed", "tolerated"})) + r"|here[ \t]+(?:for|with|to)|removed[ \t]+(?:his|her|their|the))\b")
_RESULT_OF = re.compile(r"(?i)[ \t]+(?:for|on|at|since|today|yesterday|again)\b|[ \t]*[,;][ \t]*(?:discharged|admitted|moved|transferred|isolat\w+|sent|home|cleared|swabbed)\b")
_PUT_AFTER = re.compile(r"(?i)[ \t]+(?:placed|inserted|removed|discontinued|d/c|dc|in place|patent|draining|intact|to gravity|to bag|out)\b(?![ \t]+(?:his|her|their|the|a|an|it|its|to lunch|attorney|and|all|home)\b)")
_ENDS_HERE = re.compile(r"[ \t]*(?:[.,;)\n\t|]|$)")
_TITLE_BEFORE = re.compile(r"(?i)\b(?:drs?|mrs?|ms|miss|mx|prof|doctor|nurse)\.?[ \t]*$")
_WORD_BEFORE = re.compile(r"([^\W\d_][\w'’.-]*)[ \t]+$")


def _key(word: str) -> tuple[str, bool]:
    """A word as the list writes it, and whether it is a possessive ("Scarpa's", "Homans'")."""
    low = word.replace("’", "'").lower()
    if low.endswith("'s"):
        return low[:-2], True
    return low.rstrip("'"), low.endswith("'")


def _known(key: str) -> bool:
    return key in _ALL or ("-" in key and all(part in _ALL for part in key.split("-")))


def eponym_ranges(text: str) -> list[tuple[int, int]]:
    """The places where such a name is proven to be used for a thing, each with the noun or finding after it."""
    return [(start, end) for start, end, proven in _eponyms(text) if proven]


def doubtful_eponyms(text: str) -> list[tuple[int, int]]:
    """The places where such a name may be used for a thing: worth a question, not an answer."""
    return [(start, end) for start, end, proven in _eponyms(text) if not proven]


def _eponyms(text: str) -> list[tuple[int, int, bool]]:
    out: list[tuple[int, int, bool]] = []
    words = [m for m in _WORD.finditer(text) if _known(_key(m.group())[0])]
    i = 0
    while i < len(words):
        chain = [words[i]]                               # "Neer and Hawkins-Kennedy positive", "Ivor Lewis"
        while i + 1 < len(words) and _JOINER.fullmatch(text, chain[-1].end(), words[i + 1].start()):
            i += 1
            chain.append(words[i])
        i += 1
        first, last = chain[0], chain[-1]
        key, possessive = _key(last.group())
        before = text[max(0, first.start() - 40):first.start()]
        if _TITLE_BEFORE.search(before):
            continue
        previous = _WORD_BEFORE.search(before)
        if previous and previous.group(1)[:1].isupper() and previous.group(1)[1:2].islower() and not caps_line(text, first.start()) \
                and previous.group(1).lower().strip(".") not in GENERIC_WORDS | FUNCTION_WORDS | _SAID_FIRST:
            continue                                     # "Rosa Hartmann procedure": a given name before it
        at, end = first.start(), last.end()
        alone = len(chain) == 1 and key in STANDALONE
        rare = all(_key(w.group())[0] in STANDALONE | _RARE for w in chain)
        linked = _linked(text, chain)
        sign = all(_key(w.group())[0] in SIGNS or "-" in w.group() for w in chain)
        everyday = all(_key(w.group())[0] in EVERYDAY_EPONYMS for w in chain) and not _pair(text, chain)
        strict = _FOUND_AFTER.match(text, end) if possessive or sign and not everyday else _BOTH_SIDES.match(text, end) if sign else None
        if strict and _RESULT_OF.match(text, strict.end()):
            strict = None                                # "Hoffman positive for MRSA": a person's result
        strict = strict or _STRICT_AFTER.match(text, end) or (_PUT_AFTER.match(text, end) if key == "foley" else None)
        noun = _NOUN_AFTER.match(text, end) or (_PUT_AFTER.match(text, end) if rare else None)
        loose = noun or (None if possessive else _SAID_AFTER.match(text, end))
        if strict and possessive and _OWNED.search(strict.group()) and not own_noun(key, strict.group().split()[-1]):
            strict, loose = None, strict                 # "Kelly's procedure went well"
        if strict and everyday and not possessive and _OWNED.search(strict.group()) and not own_noun(key, strict.group().split()[-1]):
            strict, loose = None, strict                 # "Lewis drain pulled", "Harris dressing changed": what any patient has
        own = loose if loose and own_noun(key, loose.group().split()[0]) else None
        strict = strict or own
        if not strict and noun and not possessive and key not in EVERYDAY_EPONYMS and not _OWNED.search(noun.group()) and not _SHARED.search(noun.group()):
            strict = noun                                # "Sylvian fissures", "Cowden syndromes": a rare name and what no person has
        if not strict and len(chain) > 1 and all(_key(w.group())[0] in SIGNS - EVERYDAY_EPONYMS for w in chain) and any(_key(w.group())[0] in STANDALONE for w in chain):
            strict = re.compile("").match(text, end)     # "(Chvostek, Trousseau)": two signs in a row, never "Thomas, Allen"
            linked = True
        if not strict and key == "goldmann" and re.search(r"\bIOP\b[^.\n]{0,14}$", before):
            strict = re.compile("").match(text, end)     # the tonometer a pressure was read with
        if strict and re.match(r"(?i)[ \t]+(?:results?|came|back)\b", text[strict.end():strict.end() + 12]):
            strict, loose = None, strict                 # "Allen's test results are back"
        if alone and _ACTS.match(text, end):
            out.append((at, end, False))                 # "Bovie called", "Snellen here for injection"
        elif alone and not strict and not noun:
            letter = re.match(r"[ \t][A-C]\b", text[end:end + 3])      # "Kerley B"
            out.append((at, end + (letter.end() if letter else 0), True))
        elif strict or (rare and noun or possessive and not _OWNED.search(loose.group() if loose else "")) and loose:
            if not linked:                               # "Grace Hartmann stain", "Nottingham, Cushing's syndrome"
                out.append((at, chain[-2].end(), False))
                at = last.start() if text[chain[-2].end():last.start()].strip() else at
            out.append((at, (strict or loose).end(), linked or at == last.start()))
        elif loose:
            out.append((at, loose.end(), False))         # "Hartmann seen", "Richmond table"
        elif possessive and _ENDS_HERE.match(text, end):
            out.append((at, end, bool(DIAGNOSED_BEFORE.search(before))))      # "history of Barrett's."
        elif rare:
            out.append((at, end, False))
    return out


# A name and the noun it is known with, where the noun alone would leave a doubt. A noun any patient has stays off
# the line of an everyday surname: "Jones dressing", "Ross procedure", "Clark levels" are asked about.
_OWN_NOUNS = {name: nouns.split() for name, nouns in (row.split(": ") for row in """
allen: test sign
amsler: grid
baker: cyst cysts
bankart: lesion tear repair
barrett: esophagus mucosa
bartholin: abscess
beck: depression inventory scale score triad
bell: palsy
bennett: fracture
berg: balance scale score
bethesda: category system
billroth: i ii
binswanger: type changes change disease
bishop: score
blalock: shunt
bowman: capsule
chance: fracture
charcot: foot joint arthropathy
chiari: network malformation
clark: level
cobb: angle elevator
colles: fracture
congo: red
cooper: ligament ligaments
denver: ii developmental
duke: criteria score
epley: maneuver
finney: pyloroplasty
fisher: grade scale
fleischner: society
foley: bag balloon to catheter catheters cath tube care
garden: classification grade
geneva: score
goldmann: applanation tonometry
gram: positive negative
haglund: deformity
hamilton: scale score
harris: hip score
hartmann: procedure pouch reversal resection takedown solution
hasson: trocar technique port cannula
hawkins: sign
hertel: exophthalmometry measurements measurement
hickman: line port catheter
hoffman: sign reflex
hoffmann: sign reflex
holter: monitor monitoring recording strip
hounsfield: units unit
hoyer: lift
humphrey: visual field
jackson: table pratt
janeway: lesion lesions
jones: criteria
katz: index score
kelly: clamp clamps forceps
kocher: clamp incision maneuver
lachman: test
lewis: leads
lewy: body bodies
lichtenstein: repair hernia
light: criteria
masson: trichrome
mayfield: pins clamp headrest holder
mayo: scissors stand score
maze: procedure
morrow: myectomy
morse: scale score fall
morton: neuroma
murphy: sign drip
nissen: fundoplication wrap
norton: scale score
osler: nodes
patrick: test
penrose: drain drains
posey: vest alarm belt
pott: fracture disease
ramsay: scale score
roth: spots
salem: sump tube
schatzki: ring
schmorl: node nodes
shafer: ring sign
simpson: biplane rule forceps
speed: test
stokes: respirations breathing
tay: sachs
thomas: splint test
thompson: test squeeze
todd: paralysis paresis palsy phenomenon
unna: boot boots
weber: test classification
weiss: ring criteria
wells: score criteria
wharton: jelly
whipple: procedure resection surgery operation
willis: circle
wilson: disease
wright: stain
""".strip().splitlines())}


def own_noun(name: str, noun: str) -> bool:
    return noun.lower().strip(" -") in _OWN_NOUNS.get(name, ())


# Two names of one thing, written with a space.
_PAIRS = frozenset({"ivor lewis", "jackson pratt", "austin flint", "graham steell", "grey turner", "swan ganz", "watson jones", "smith petersen", "carey coombs", "dix hallpike", "hill sachs",
                    "salter harris", "clavien dindo", "lund mackay", "wong baker", "hawkins kennedy", "kellgren lawrence", "virchow robin", "li fraumeni", "child pugh", "mallory weiss",
                    "guillain barre", "guillain barré", "steri strip", "passy muir", "charcot marie", "marie tooth", "blalock taussig", "harvey bradshaw", "truelove witts", "caton deschamps"})


def _pair(text: str, chain: list[re.Match]) -> bool:
    """Two names of one thing: "Jackson Pratt", "Salter-Harris"."""
    return len(chain) == 2 and f"{_key(chain[0].group())[0]} {_key(chain[1].group())[0]}" in _PAIRS


def _linked(text: str, chain: list[re.Match]) -> bool:
    """The names of a chain share the noun after them: joined by "and", "/" or a hyphen, or a known pair. Two names
    with only a space between them are somebody's, and a comma ends the first."""
    for one, two in zip(chain, chain[1:]):
        between = text[one.end():two.start()].strip().lower()
        if not (between in ("and", "or", "&", "/", "-") or not between and f"{_key(one.group())[0]} {_key(two.group())[0]}" in _PAIRS):
            return False
    return True


# Signs and tests: "positive" or "neg" after one is a finding. After any other name it may be a person's result.
SIGNS = frozenset("""
neer hawkins hoffmann hoffman phalen tinel finkelstein lachman mcmurray spurling romberg homans homan murphy mcburney rovsing trousseau chvostek kernig brudzinski
babinski speed yergason jobe patrick faber thompson allen adson roos durkan froment wartenberg apley ober thomas trendelenburg lasegue lasègue bragard waddell gower gowers
coombs rinne weber schober gaenslen kehr cullen moro galant ortolani barlow galeazzi pivot kleiger drawer hoover hallpike dix-hallpike drawer empty gerber drop
nikolsky auspitz darier shafer seidel tensilon schirmer snellen kleihauer nitrazine gram osler janeway levine pemberton cozen mill maudsley noble ely
""".split())

# What stands before the name of a disease and hardly before a person's.
DIAGNOSED_BEFORE = re.compile(
    r"(?i)(?:\b(?:h/o|hx(?: of)?|history of|dx(?:'d)?(?: of| with)?|diagnosed with|diagnosis of|r/o|rule out|ruled out|pmh|pmhx|known|suspected|possible|probable|likely|due to|"
    r"secondary to|2/2|c/w|consistent with|concern(?:ing)? for|suspicious for|suggestive of|evaluat(?:e|ion) (?:for|of)|assess(?:ed)? for|mild|severe|early|late|advanced|juvenile|refractory|active|"
    r"has|had|have|having|for|of|and|or|with|w/|without|vs\.?|no|died of)|[:,;+(/])[ \t]*$")
# What a person has too, after a possessive.
_OWNED = re.compile(r"(?i)\b(?:procedure|operation|incision|position|tube|boots?|splint|collar|dressing|drains?|catheters?|cath|line|scores?|levels?|class|scale|index|bypass|excision|tumou?r|shunt|"
                    r"tests?|testing|studies|study|chart|scan|screen(?:ing)?|assessment|repair|lesions?|ulcers?|tears?|foot|joint|valves?|brace|cast|mask|bag|hose|prep|vest|belt|alarm|changes)\b")
# What a patient can have, or what is done to one: "Ivor gastrectomy", "Bartter fistula closed".
_SHARED = re.compile(r"(?i)\b(?:fractures?|fistula|diverticulum|gastrectomy|gastrojejunostomy|gastric|osteotomy|manipulation|anastomosis|filter|lines?|suction|nodules?|contracture|tendon|sclerosis|inventory|questionnaire|network|hernia|cysts?|carcinoma|lymphoma|sarcoma|neuropathy|dementia|ataxia|tremor|chorea|measurements?|crisis|needles?|sutures?|staples?|vein|artery|stent|graft|flap|fusion|nail|"
                     r"plate|screws?|wires?|pins?|thyroiditis|purpura|disease|system|frame|table|unit|units|type|stages?|staging|grades?|category|cells?|space|spaces|tonsils?|laryngoscope|prep|approach|deformity)\b")
_SAID_FIRST = frozenset("""positive negative pos neg bilateral modified standard no equivocal mild severe placed plan procedure exam drains
right left """.split())
