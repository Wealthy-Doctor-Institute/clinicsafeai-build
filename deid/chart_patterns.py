"""Rules for what charts hold beyond the labelled notes of `deid/recognizers.py` (2026-12-22): operative,
pathology and radiology reports, handoffs, dictation, notes in capitals, e-mail, appeals, Canadian forms.

Each entry is (category, pattern, score). The group "v" is the value when the pattern also reads what is
around it; a group "n" is a run of words that may be a name, and `name_run` ends it at the first word that is
none ("RN Case Manager", "DR. SHIN WILL"); "t" is the same after a title or before a credential, "m" the same
with two words at least, "c" a name in a line of capitals, "f" a facility, school or employer, "a" the letters of one ("MGH"), "p" a town. `chart_hits` applies them all.

The rules name the grammar around an identifier (a role, a credential, a relative, a verb of living or
working, the label of a number), not the identifiers. Every repetition is bounded, so a long run takes
time proportional to its length (SEC-10).
"""

from __future__ import annotations

import re

from .ages import OLD, OLD_DECADE, OLD_IN_ORDER, OLD_IN_WORDS, OLD_NOUN
from .context import FUNCTION_WORDS, GIVEN_WORD_NAMES, PERSON_VERBS, caps_line
from .names import COMMON_WORDS
from .rule_runner import Rules
from .taxonomy import CLINICAL_TERMS, COUNTRIES, COUNTRY_CODES, PAYER_NAMES, US_STATES, drug_like
from .vocabulary import ACRONYMS, BRANDS, CREDENTIAL, CREDENTIAL_ALONE, CREDENTIALS_ONLY, GENERIC_WORDS, MEDICINES

# -- building blocks -----------------------------------------------------------------------------------------------
_UP = "A-ZÀ-ÖØ-ÞĀ-ɏΑ-ΩΆ-ΏА-ЯЁḀ-ỿ"
_LO = "a-zß-öø-ÿĀ-ɏα-ωά-ώа-яёḀ-ỿ"
TOK = rf"(?:St\.[{_UP}][{_LO}]{{2,20}}|[{_UP}][{_LO}][{_UP}{_LO}'’ʻ-]{{0,40}}|[{_UP}]['’][{_UP}][{_LO}][{_UP}{_LO}'’-]{{0,40}})"
CAPS = rf"(?:[{_UP}][{_UP}'’-]{{1,40}})"
PARTICLE = (r"(?:de la|de los|de las|van der|van den|van de|del|della|de|la|van|von|der|di|da|dos|das|do|bin|ibn|al|el|ter|ten|le|du|"
            r"St\.|st\.)")
_MORE = rf"(?:[ ](?:[A-Z]\.?(?![\w'’-])|{PARTICLE}[ ]{TOK}|{TOK}))"
FULL = rf"{TOK}{_MORE}{{1,3}}"                                       # two to four words
SURNAME_FIRST = rf"{TOK}(?:[ -]{TOK})?,[ ](?:{TOK}|[A-Z]\.(?![A-Za-z]))(?:[ ](?:[A-Z]\.?(?![\w'’-])|{TOK})){{0,2}}"
_START = r"(?<![\w'’-])"
_MONTHS = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|"
           r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")                                   # without May
_MONTH = _MONTHS[:-1] + r"|May)"
_D = r"(?:0?[1-9]|[12]\d|3[01])"
_ORDINAL = (r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|"
            r"sixteenth|seventeenth|eighteenth|nineteenth|twentieth|twenty[- ](?:first|second|third|fourth|fifth|sixth|seventh|eighth|"
            r"ninth)|thirtieth|thirty[- ]first)")
_UNITS_AFTER = r"(?![ \t]*(?:mg|mcg|ml|mL|units?|g|kg|times|x|tabs?|days?|weeks?|months?|hours?|%|/))"
_OLD_AGE = rf"(?:{OLD}|(?i:{OLD_IN_WORDS}))"
KIN = (r"(?:(?:step|grand|god|foster |half[- ])?(?:mother|father|mom|dad|daughter|son|sister|brother|child|parent)(?:-in-law)?|"
       r"mum|mama|grandma|grandpa|wife|husband|spouse|partner|fianc[eé]e?|girlfriend|boyfriend|cousin|niece|nephew|aunt|uncle|"
       r"(?:ex-|late )(?:wife|husband)|sibling|twin|caregiver|carer|guardian|neighbou?r|friend|roommate|housemate|landlord|landlady|"
       r"sponsor|supervisor|boss|co-?worker|teacher|coach|pastor|chaplain|interpreter|translator|attorney|lawyer|"
       r"case ?worker|social worker|probation officer|parole officer|home health aide|aide|sitter|nanny|poa|hcp|proxy|"
       r"dtr(?:-in-law)?|dau|fob|mob|hubby|stepdad|stepmom|hcpoa|dpoa|mpoa)")
_SOMEBODY = rf"(?:patient|pt|client|resident|man|woman|lady|gentleman|male|female|widow(?:er)?|{KIN})"
_ROLE_IN_BRACKETS = (r"(?:patient|pt|client|resident|self|nurse|rn|pharmacist|doctor|therapist|social worker|case manager|research coordinator|"
                     r"coordinator|interpreter|manager|supervisor|teacher|witness|attending|pcp)")
_KIN_MANY = (r"(?:sons|daughters|children|kids|brothers|sisters|siblings|grandchildren|grandsons|granddaughters|parents|nieces|nephews|friends|roommates|"
             r"dads|moms|mothers|fathers|twins|triplets|babies|wives|husbands|aunts|uncles|cousins|grandparents|neighbou?rs|partners)")
_ID = r"(?=[A-Za-z0-9/-]{0,20}\d[A-Za-z/-]{0,6}\d[A-Za-z/-]{0,6}\d[A-Za-z/-]{0,6}\d)(?!(?:19|20)\d{2}-\d{1,2}-\d{1,2}(?!\d)|\d{1,2}/\d{1,2}/)[A-Za-z0-9][A-Za-z0-9/-]{3,24}(?![\w-])"
_NO = r"(?i:[ \t]*(?:\b(?:id|no|nos|num|number|nbr|card|code)\b\.?|#))"
_CREDENTIAL_SOLO = r"(?:RN|LPN|LVN|CNA|NP|PA-C|CRNA|CNM|RPh|PharmD|LCSW|LMSW|APRN|CRNP|DNP|FNP)"
_STATES = r"(?:" + "|".join(sorted({s.title().replace(" Of ", " of ") for s in US_STATES if len(s) > 2}, key=len, reverse=True)) + r")"
_STATE_CODES = r"(?:" + "|".join(sorted(s.upper() for s in US_STATES if len(s) == 2)) + r"|AB|BC|MB|NB|NL|NS|NT|NU|ON|PE|PEI|QC|SK|YT)"
_PROVINCES = (r"(?:Ontario|Quebec|Québec|British Columbia|Alberta|Manitoba|Saskatchewan|Nova Scotia|New Brunswick|"
              r"Newfoundland(?: and Labrador)?|Prince Edward Island|Yukon|Nunavut|Northwest Territories)")
_PLACE_WORD = rf"(?:(?:St|Ste|Mt|Ft|Pt)\.|[{_UP}][{_LO}][{_UP}{_LO}'’-]{{0,30}})"
PLACE = rf"{_PLACE_WORD}(?:[ -](?:{_PLACE_WORD}|d['’][{_UP}][{_LO}]{{1,20}}|(?:of|or|du|de la|de|la|the|on|upon|by the)[ ]{_PLACE_WORD})){{0,3}}"
_DIRECTION = r"(?:(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West)\.?[ ])"
_ROAD = (r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Way|Place|Pl|Terrace|Ter|Parkway|Pkwy|Circle|Cir|"
         r"Highway|Hwy|Trail|Trl|Square|Sq|Loop|Crescent|Cres|Plaza|Alley|Turnpike|Pike|Crossing|Row|"
         r"STREET|ST|AVENUE|AVE|ROAD|RD|BOULEVARD|BLVD|DRIVE|DR|LANE|LN|COURT|CT|WAY|PLACE|TERRACE|PARKWAY|PKWY|CIRCLE|HIGHWAY|HWY|TRAIL)")
# Ends of a street that are words of their own: a road only before a town or a line end.
ROAD_MORE = r"(?:Pt|Pointe?|Run|Pass|Path|Xing|Walk|Cv|Cove|Bend|Bnd|Hills?|View|Vw|Ridge|Rdg|Hollow|Manor|Glen|Grove|Landing|Trace|Knoll|Meadows?|Springs?|Brook|Mews|Close|Quay)"
_UNIT = r"(?:\.?,?[ \t]+(?:(?i:apt|apartment|suite|ste|unit|bldg|building|fl|floor|rm|lot)\.?[ \t]*#?[ \t]*|#[ \t]*)[A-Za-z0-9-]{1,6}\b)?"
_CONNECTOR = r"(?:of the|of|the|and|&|for|de la|de)"
_NAME_WORD = rf"(?:(?:St|Ste|Mt)\.|[{_UP}][{_UP}{_LO}'’-]{{1,30}})"
_FACILITY = (r"(?:Hospitals?|Medical Cent(?:er|re)|Health Cent(?:er|re)|Health Sciences Cent(?:er|re)|Medical Group|Medical Associates|Clinics?|"
             r"Health System|Health Network|Healthcare|Health|Infirmary|Family Practice|Family Medicine|Family Health|Internal Medicine|Pediatrics|"
             r"Surgery Center|Surgical Center|Cancer Center|Cancer Institute|Heart Institute|Urgent Care|Imaging Center|Orthopa?edics|"
             r"Dermatology|Cardiology|Rheumatology|Dental|Eye Center|Eye Institute|Physicians|Specialists)")
_CARE_HOME = (r"(?:Nursing Home|Care Cent(?:er|re)|Assisted Living|Senior Living|Memory Care|(?:Skilled )?Nursing Facility|"
              r"(?:Nursing|Health)(?: Center)? (?:and|&) Rehab(?:ilitation)?(?: Cent(?:er|re))?|Rehab(?:ilitation)?(?: Cent(?:er|re))?|Hospice|"
              r"(?:Lutheran|Methodist|Baptist|Jewish|Masonic|Veterans|Veterans'|Retirement|Group) Home|Retirement (?:Community|Village)|Manor)")
_COMPANY = (r"(?:Elementary(?: School)?|Middle School|High School|Preschool|Academy|Montessori|Head Start|Day ?care|School District|College|University|Church|"
            r"Parish|Synagogue|Mosque|Funeral Home|Mortuary|Shelter|Treatment Cent(?:er|re)|Recovery Cent(?:er|re)|Fire Department|Police Department|Health Department|"
            r"Sheriff's Office|Correctional (?:Facility|Center|Institution)|Detention Center|Credit Union|Library|Logistics|Manufacturing|Industries|"
            r"Construction|Trucking|Farms|Motors|Foods|Bakery|Lumber|Steel|Railroad|Airlines|Senior Center|Community Center|Community Services|League|Country Club|Soccer Club|Reference Labs?|"
            r"Pharmacy|Drug Store|Drugs|Laborator(?:y|ies)|Home Medical|Medical Supply)")

# Days known by a name, and parts of a year: more exact than the year that may stay, so the reviewer is asked.
NAMED_DAYS = (r"(?:Christmas(?:[ ](?:Day|Eve))?|Thanksgiving(?:[ ]Day)?|Easter(?:[ ](?:Sunday|Monday))?|Halloween|New Year['’]?s(?:[ ](?:Day|Eve))?|Good Friday|Black Friday|Ash Wednesday|Mardi Gras|Cinco de Mayo|"
              r"Passover|Yom Kippur|Rosh Hashanah|Hanukkah|Diwali|Ramadan|Eid|Juneteenth|(?:Labor|Labour|Memorial|Independence|Veterans|Presidents['’]?|Columbus|Valentine['’]?s|Mother['’]?s|Father['’]?s|"
              r"St\.? Patrick['’]?s|Boxing|Canada|Victoria|Remembrance|Anzac|Martin Luther King|MLK)[ ]Day)")
PARTS_OF_A_YEAR = r"(?:(?:Q[1-4]|[1-4]Q)[ ,/-]?(?:19|20)\d{2}|(?i:spring|summer|fall|autumn|winter)(?i:[ ]of)?[ ](?:19|20)\d{2})"

_RECORD_WORD = (r"(?:mrn|mr|urn?|nhs|chi|phn|hcn|chart|records?|file|folder|acct|account|invoice|inv|bill|statement|claim|case|docket|encounter|enc|visit|csn|fin|har|admission|adm|episode|order|accession|acc|"
                r"specimen|sample|requisition|req|rx|prescription|script|auth|authorization|referral|ref|reference|confirmation|conf|booking|ticket|incident|tracking|parcel|policy|member|subscriber|group|grp|plan|"
                r"cert(?:ificate)?|medicaid|medicare|card|passport|permit|licen[cs]e|lic|registration|reg|registry|employee|emp|staff|badge|student|patient|pt|client|donor|recipient|subject|participant|study|trial|"
                r"serial|sn|s/n|device|implant|pump|pacemaker|generator|lead|asset|equipment|unit|bag|tag|plate|vin|vehicle|locker|barcode|label|band|wristband|bracelet|voucher|form|document|doc|batch|"
                r"(?:hosp(?:ital)?|lab|unit|our|your)[ ](?:no|ref|id)|key|id)")
_DATE_SHAPE = r"(?:\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|(?:19|20)\d{2}(?:-(?:19|20)?\d{2})?|\d{1,2}[/-]\d{1,2}|\d{5}-\d{4}|\d{3}[-.]\d{3}[-.]\d{4}|\d{3}[-.]\d{4})(?![\w-])"

# -- the patterns ------------------------------------------------------------------------------------------------------
CHART_PATTERNS: list[tuple[str, str, float]] = [
    # dates in more forms: "28Oct2026", "3/2019", "Oct-3-2026", "2026.03.14", "5 March", "MARCH 3", "the 15th"
    ("DATE", rf"(?<!\w)\d{{1,2}}(?i:{_MONTH})(?:\d{{4}}|\d{{2}})(?!\w)", 0.92),
    ("DATE", r"(?<![\w/.-])(?:0?[1-9]|1[0-2])/(?:19|20)\d{2}(?![\w/-])", 0.8),
    ("DATE", rf"(?<![\w.]){_D}\.{_D}\.\d{{2}}(?![\w.])", 0.7),
    ("DATE", r"(?<![\w.])(?:19|20)\d{2}\.(?:0?[1-9]|1[0-2])\.(?:0?[1-9]|[12]\d|3[01])(?![\w.])", 0.85),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})[-/]{_D}[-/,](?:\d{{4}}|\d{{2}})(?!\d)", 0.9),
    ("DATE", rf"(?<!\w)(?:19|20)\d{{2}}[- /](?i:{_MONTH})[- /]{_D}(?!\d)", 0.9),
    ("DATE", rf"(?<![\w/.-]){_D}(?:(?:st|nd|rd|th)(?:[ ]of)?[ ](?i:{_MONTH})|[ ]{_MONTHS})(?![\w])(?:,?[ ]'\d{{2}}(?!\d))?", 0.75),
    ("DATE", rf"(?<!\w)(?i:{_MONTHS})\.?[ ]{_D}(?:st|nd|rd|th)?(?:,?[ ](?:(?:19|20)\d{{2}}|'\d{{2}}))?(?![\d:/.%-]\d|\w){_UNITS_AFTER}", 0.75),
    ("DATE", rf"(?<!\w)(?i:may)[ ]{_D}(?:(?:st|nd|rd|th)(?:,?[ ](?:19|20)\d{{2}})?|,?[ ](?:19|20)\d{{2}})(?!\w)", 0.85),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})\.?[ ]{_D}[ ]?[-–][ ]?{_D}(?:,?[ ](?:19|20)\d{{2}})?(?!\w){_UNITS_AFTER}", 0.8),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})\.?,?[ ]'\d{{2}}(?!\d)", 0.75),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})[ ](?:(?i:the)[ ])?(?i:{_ORDINAL})(?!\w)(?:,?[ ](?i:(?:twenty twenty|twenty|nineteen|two thousand)(?:[ -](?:and[ ])?[a-z]+){{0,2}}))?", 0.85),
    ("DATE", r"\b(?i:on|by|since|until|till|before|after|through)[ ](?P<v>the[ ](?:[12]?1st|[12]?2nd|[12]?3rd|\d{1,2}th|3[01](?:st|th)))\b"
             r"(?![ -](?i:percentile|rib|ribs|floor|toe|finger|digit|metatarsal|metacarpal|day|week|month|year|grade|attempt|visit|dose|cycle|nerve|line|intercostal|"
             r"ventricle|birthday|century|street|avenue|ave|st|trimester|session|time|try|stage|hospital|and \d|or \d))", 0.7),
    ("DATE", r"(?<!\d)(?P<v>(?:19|20)\d{2}-\d{2}-\d{2})T\d{2}:?\d{2}", 0.9),
    ("DATE", r"(?<![\w-])(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:\d{4}(?:\d{2})?)?(?![\w-])", 0.6),
    ("DATE", r"(?<![A-Za-z])(?i:d[o0]b|date of birth|birth ?date)[ \t]*[:#]?[ \t]*(?P<v>\d{6})(?!\d)", 0.9),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})[ ]\d{{1,2}}(?:st|nd|rd|th)?,?[ ](?i:nineteen|twenty|two thousand)(?:[ -](?:and[ ])?[a-z]+){{1,2}}", 0.9),
    ("DATE", r"\b(?i:born)\b[^.;\n\d]{0,40}?[ ]in[ ](?P<v>1[89]\d{2})\b", 0.85),                                # a year that shows an age over 89
    ("DATE", r"\b(?i:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?i:day|nesday|sday|rsday|urday)?\.?,?[ ]\d{1,2}/\d{1,2}(?![\d/])", 0.9),
    ("DATE", rf"\b(?i:in|since|around|by|until|through|last|this past|early|mid|late)[- ](?P<v>(?i:{_MONTHS})\b|May\b)(?![ ]?\d|[ ](?:of[ ])?\d{{4}})(?=[ \t]*(?:[.,;)\n]|$|\w))", 0.7),
    ("DATE", r"\b(?i:placed|removed|inserted|dated|seen|admitted|discharged|started|stopped|collected|drawn)[ ](?P<v>(?:0?[1-9]|1[0-2])\.(?:0[1-9]|[12]\d|3[01]))(?!\.?\d|%)(?![ ]?(?:mg|mcg|ml|mL|cm|mm|units?|kg|g)\b)", 0.6),
    ("DATE", rf"\b(?i:on|since|began|started|onset|until|by|from|before|after|through|dated|last|due)[ ](?P<v>(?i:may)[ ]{_D})(?![\w/%]|[.-]\d){_UNITS_AFTER}", 0.75),
    ("DATE", rf"\((?P<v>{_MONTHS}|May)\)", 0.75),                                                               # "Cr 3.1 (Aug) -> 3.4"
    # the same dates with spaces or signs in them, a month glued to its year, a year and a month
    ("DATE", r"(?<![\w/.-])\d{1,2}[ ]?([/.-])[ ]?\d{1,2}[ ]?\1[ ]?(?:19|20)\d{2}(?!\d)", 0.85),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})\.?[ ]{_D}[ ]?,[ ]?(?:19|20)\d{{2}}(?!\d)", 0.9),
    ("DATE", rf"(?<!\w)(?i:{_MONTH})(?:[ ]of[ ])?(?:19|20)\d{{2}}(?!\d)", 0.85),
    ("DATE", r"(?<![\w.])\d{1,2}\.(?:I{1,3}|IV|VI{0,3}|IX|XI{0,2}|V|X)\.(?:19|20)\d{2}(?!\d)", 0.9),
    ("DATE", r"(?<![\w/.-])(?:19|20)\d{2}-(?:0[1-9]|1[0-2])(?![\w/-])", 0.7),
    ("DATE", r"(?<![\w/.-])(?P<v>(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/(?:\d{4}|\d{2}))?)(?=[ ]?@|/(?![\d/]))", 0.8),
    ("DATE", r"\b(?i:visit|seen|f/u|fu|on|since|until|labs?|appt|d/?c(?:'?d)?|adm(?:it(?:ted)?)?|surgery|due|started|dated?|last|next|readmit(?:ted)?|moved to|rescheduled(?: to)?)[ ]:?[ ]?(?P<v>(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01]))"
             r"(?![\w/%-]|\.\d|[ ]?(?:x\b|times|days?|weeks?|wks?|months?|mos?|hours?|hrs?|h\b|min|mg|mcg|ml|units?|tabs?|puffs?|cm|mm|yrs?|years?|visits?|doses?|cycles?|of\b|out of))", 0.7),
    ("DATE", r"(?<![\w/.-])(?P<v>(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01]))(?=[ ](?:f/u|labs|visit|appt|note|admission|surgery)\b)", 0.65),
    ("DATE", r"(?<![\w/.-])(?=[\dOoIl]{1,2}/[\dOoIl]{1,2}/[\dOoIl]{2,4}(?!\w))(?=(?:[OoIl/]{0,3}\d){4})[\dOoIl]{1,2}/[\dOoIl]{1,2}/[\dOoIl]{2,4}", 0.85),      # "O7/11/1952": text recognition
    ("DATE", rf"(?<!\w)(?i:{_MONTH})[ ]the[ ]\d{{1,2}}(?:st|nd|rd|th)\b", 0.9),
    ("DATE", r"\b(?P<v>[Tt]he[ ]\d{1,2}(?:st|nd|rd|th))(?=[ ](?:appt|appointment|visit|at[ ]\d))", 0.75),
    ("DATE", rf"\b{NAMED_DAYS}(?:,?[ ](?:19|20)\d{{2}})?\b(?![ ](?:tree|cactus|dinner|cards?|party|carol))|\b{PARTS_OF_A_YEAR}\b", 0.2),
    ("DATE", r"\b(?i:week of)[ ](?P<v>the[ ]\d{1,2}(?:st|nd|rd|th))\b", 0.8),
    ("DATE", r"\b[Bb]\.[ ]?(?P<v>1[89]\d{2})\b", 0.85),
    # ages over 89, in figures and in words: "turns 103", "93F", "died at 95", "she is ninety-two", "Age of 95", "Patient (91)"
    ("AGE", rf"\b(?i:turns|turned|turning)[ ](?P<v>{_OLD_AGE})(?!\w)", 0.9),
    ("AGE", rf"\b(?i:died|dead|dies|passed(?: away)?|passing|deceased|lived|living|expired|death)\b[^.;:\n\d]{{0,40}}?[ ](?i:at|to|age|aged|of)[ ]"
            rf"(?P<v>{_OLD_AGE})\b(?![%/.:]\d)", 0.85),
    ("AGE", rf"\b(?i:age[ds]?)(?:[ \t]*[:=-]?[ \t]*|[ ](?i:of|is|was|about|approximately|nearly|almost|over|now)[ ])(?P<v>{_OLD_AGE})(?![\w%]|[/.]\d)", 0.85),
    ("AGE", rf"(?<![\w./-])(?P<v>{OLD})(?:[ -]?(?i:years?|yrs?|y))?(?:[ -](?i:old|of age))?[ ]?(?:[MF]|(?i:male|female|man|woman|gentleman|lady))(?!\w)", 0.85),
    ("AGE", rf"(?<![\w-])(?P<v>(?i:{OLD_IN_WORDS}|{OLD_DECADE}))[ -](?i:male|female|man|woman|gentleman|lady)(?!\w)", 0.85),
    ("AGE", rf"(?<![\w./-])(?P<v>{OLD}|(?i:{OLD_IN_WORDS}))[ -]?(?i:years?[ -](?:old|young)|(?:years?|yrs?) of age|y[./]?[ ]?o\.?|yrs?)(?!\w)", 0.88),
    ("AGE", rf"(?<![\w./-])(?P<v>{OLD})(?i:y)(?![\w/])", 0.8),
    ("AGE", rf"\b(?i:she|he|who|they|{_SOMEBODY})(?:['’]s|[ ](?i:is|was|just turned|will be))"
            rf"[ ](?i:(?:now|almost|nearly|already|over)[ ])?(?P<v>{_OLD_AGE})(?=[ \t]*(?:[.,;)]|$|\n|(?i:and|but|when|years?|yrs?|now|next|in|on|this)\b))", 0.8),
    ("AGE", rf"\b(?:Mr|Mrs|Ms)\.?[ ]{TOK}[ ](?:is|was)[ ](?P<v>{_OLD_AGE})(?=[ ]*(?:[.,;)]|$|\n|and\b|when\b))", 0.85),
    ("AGE", rf"[A-Z][{_LO}'’-]+,[ ](?P<v>{OLD})(?=,[ ][a-z])", 0.8),                                     # "Hester Vandeventer, 98, no pulse"
    ("AGE", rf"(?:\b(?i:{_SOMEBODY})|\b(?:Mr|Mrs|Ms|Miss|Mx)\.?[ ]{TOK}(?:[ ]{TOK})?)[ ]\((?P<v>{_OLD_AGE})(?:[ ]?[,/]?[ ]?[MF])?\)", 0.85),
    ("AGE", rf"(?<![\w./-])(?P<v>{OLD})(?:st|nd|rd|th)[ ](?i:birthday|year)\b", 0.88),
    ("AGE", rf"\b(?P<v>(?i:{OLD_IN_ORDER}))[ ](?i:birthday|year of (?:life|age))\b", 0.88),
    # "in her early nineties" is a person's age; "in the nineties" is a time, "sats in the 90s" a measurement
    ("AGE", rf"\b(?i:his|her|their|my|your|our|whose)[ ](?i:(?:(?:mid|late)[- ])?(?:eighties|80['’]?s)[ ]?(?:-|or|to|and|/)[ ]?)?(?P<v>(?i:{OLD_DECADE}))", 0.85),
    ("AGE", rf"\b(?i:man|woman|lady|gentleman|male|female)[ ]in[ ](?P<v>(?i:{OLD_DECADE}))", 0.85),
    ("AGE", rf"\b(?P<v>(?i:{OLD_NOUN}|(?:tenth|eleventh|twelfth|1[0-2]th) decade))\b", 0.88),
    ("AGE", r"\b(?i:age[ ]?/[ ]?(?:sex|gender)|(?:sex|gender)[ ]?/[ ]?age)[ \t]*:?[ \t]*(?:[MF][ ]?/[ ]?)?(?P<v>\d{2,3})\b", 0.9),

    # people with a title, a role or a credential
    ("DOCTOR", rf"\b(?:DRS?|Drs|Doctor|doctor|DOCTOR|Professor|Prof)\b[ ]?\.?[ ](?P<t>{TOK}(?:{_MORE}){{0,2}}|{CAPS}(?:[ ](?:[A-Z]\.|{CAPS})){{0,2}})", 0.86),
    ("DOCTOR", rf"\b(?:Charge|CHARGE|Relief|Preceptor|Orienting|Tech|Extern|Student)[ ]?:[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.86),
    ("DOCTOR", rf"\bDr[ ]?\.?[ ]?(?P<t>[A-Z][ ]{TOK}|[{_UP}]\.[ ]?(?:[{_UP}]\.[ ]?)?{TOK}|{TOK}(?:{_MORE}){{0,2}})", 0.86),
    ("DOCTOR", rf"\bDra\.?[ ](?P<t>{TOK}(?:{_MORE}){{0,2}})", 0.86),
    ("PERSON", rf"\b(?:Sra?|Srta|Mme|Mlle|Herr|Frau|Monsieur|Madame|Señora?)\b\.?[ ](?P<t>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("PERSON", rf"\b(?:MR|MRS|MISS)\b\.?[ ](?P<n>{CAPS}(?:[ ](?:[A-Z]\.|{CAPS})){{0,2}})|\bMS\.[ ](?P<n2>{CAPS}(?:[ ](?:[A-Z]\.|{CAPS})){{0,2}})", 0.86),
    ("PERSON", rf"\b(?i:nurse|sister|pastor|rev(?:erend)?|rabbi|imam|deacon|officer|detective|deputy|sgt|sergeant|judge|coach|chaplain|aide|interpreter|"
               rf"scribe|attorney|adjuster|caseworker|case manager|social worker|midwife|pharmacist|driver|coordinator|investigator|translator|escort|"
               rf"dietitian|dietician|hygienist|optometrist|dentist|podiatrist|counselor|navigator|technician|trainer)\b\.?:?[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("DOCTOR", r"\bdr\.?[ ](?P<n>[a-z][a-z'-]{2,20})\b", 0.86),
    ("DOCTOR", r"\b(?:hi|hello|hey|dear|for|to|about|per|see|saw|told|tell|from|thanks|thank you|and|with|by|w/),?[ ]doctor[ ](?P<n>[a-z][a-z'-]{2,20})\b", 0.86),
    # "Rosa Kim, MD", never "lives in South Carlosport, MD" or "Jimenezbury, MD 53553": MD, PA, DC... are states too
    ("DOCTOR", rf"(?<!\b[Ii]n )(?<![Ff]rom )(?<![Nn]ear ){_START}(?P<t>{FULL}),?[ ]\(?(?:{CREDENTIAL_ALONE})(?![ ]\d{{5}})", 0.86),
    ("DOCTOR", rf"(?<!\b[Ii]n )(?<![Ff]rom )(?<![Nn]ear )(?<!\d ){_START}(?P<t>{FULL}|{SURNAME_FIRST}),[ ]?\(?(?:{CREDENTIAL})(?![ ]\d{{5}})", 0.86),
    ("DOCTOR", rf"{_START}(?P<t>{CAPS}(?:[ ](?:[A-Z]\.?|{CAPS})){{1,3}}|{CAPS},[ ]{CAPS}(?:[ ][A-Z]\.?)?),?[ ]\(?(?:{CREDENTIAL_ALONE})", 0.86),
    ("DOCTOR", rf"{_START}(?P<t>{TOK}(?:[ ][A-Z]\.?)?),?[ ]{_CREDENTIAL_SOLO}(?!\w)", 0.85),
    ("DOCTOR", rf"(?<![\w.])(?P<t>[{_UP}]\.[ ]?(?:[{_UP}]\.[ ]?)?{TOK}),?[ ]\(?(?:{CREDENTIAL})", 0.86),
    ("DOCTOR", rf"\b(?:RN|LPN|NP|MD|DO|PA|CNA|CRNA|PharmD|RPh|MA|Tech|Provider)[ ]?:[ ](?:(?:Dr|DR)\.?[ ])?(?P<t>{TOK}(?:{_MORE}){{0,2}}|{SURNAME_FIRST})", 0.86),
    ("DOCTOR", rf"\b(?i:presenter|surgeon|attending|resident|fellow|assistant|assist|anesthesia|anesthesiologist|endoscopist|operator|physician|provider|"
               rf"radiologist|pathologist|cardiologist|hospitalist|consultant|prescriber|interpreting md|reading md|pcp|referring|nurse|circulator|scrub)[ ]?:[ ](?:(?:Dr|DR)\.?[ ])?(?P<t>{TOK}(?:{_MORE}){{0,2}}|{SURNAME_FIRST})", 0.86),
    ("DOCTOR", rf"(?<!,[ ])(?<![\w-]){_CREDENTIAL_SOLO}[ ](?P<t>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("DOCTOR", rf"(?<![,\w][ ])(?<![\w,-])MD[ ](?P<v>(?!Notif|Aware|Paged|Called|At|In|To|Order|Visit|Note){TOK})(?=[ ](?:notified|aware|paged|called|informed|updated|here|at bedside|in to see|to see)\b)", 0.85),
    ("DOCTOR", rf"\b[A-Za-z]{{0,20}}(?:ology|iatry|iatrics|surgery|medicine|therapy|transplant|trauma|hospice|ortho|cards|neuro|heme|onc|renal|palliative)[ ]\((?:Dr\.?[ ])?(?P<n>{TOK}(?:[ ]{TOK})?)\)", 0.85),
    ("DOCTOR", rf"\b(?i:by|with|per|from|cc:?|attending:?|surgeon:?)[ ](?P<v>[{_UP}]\.[ ]?(?:[{_UP}]\.[ ]?)?{TOK})(?![\w'’-])", 0.85),
    ("DOCTOR", rf"\b(?i:dictated|transcribed|reported|performed|interpreted|read|reviewed|verified|administered|given|signed|authenticated|entered|written|"
               rf"ordered|referred|seen|taken|completed|prepared|collected|witnessed)[ ](?:(?i:and[ ][a-z]{{3,14}}[ ]))?(?:(?i:out|off|electronically)[ ])?(?i:by)[ ]?:?[ ](?P<n>{SURNAME_FIRST}|{FULL}|{CAPS}(?:[ ](?:[A-Z]\.?|{CAPS})){{1,2}})", 0.85),
    ("DOCTOR", rf"{_START}(?P<t>{SURNAME_FIRST}|{FULL})[ ]\((?i:attending|resident|fellow|intern|pcp|surgeon|hospitalist|consultant|np|pa|rn|md|do)\)", 0.86),
    ("DOCTOR", rf"(?:^|(?<=[\n:/,(]|[|])[ \t]?|(?<=[ ])(?:by|with|w/|on|per|from|and|or|for|to|seen)[ ])(?P<t>[{_UP}]\.[ ]?(?:[{_UP}]\.[ ]?)?{TOK})(?![\w'’-])", 0.8),
    ("DOCTOR", rf"\b(?!(?:caused|manufactured|covered|approved|denied|complicated|preceded|characterized|affected|followed|sponsored|owned|supported)\b)[a-z]{{3,14}}ed[ ]by[ ](?P<m>{FULL})", 0.84),
    ("PERSON", rf"\b(?i:report(?:ed)? to|spoke (?:with|to)|talked (?:with|to)|met with|discussed with|d/w|contact|ask for|c/o|care of|on behalf of|given to|faxed to|signed out to|"
               rf"letter to|message (?:from|for)|call from|called by|this is|I am|I'm)[ ](?P<m>{FULL})", 0.84),
    ("DOCTOR", rf"\b(?i:prescriber|prescribed by|ordering|dispensed by)[ ]:?[ ]?(?:(?:Dr|DR)\.?[ ])?(?P<m>{SURNAME_FIRST}|{FULL})", 0.86),
    ("DOCTOR", rf"\b(?:RN|LPN|CNA|NP|MD)[ ]:?[ ]?(?P<v>[{_UP}]\.[ ]?{CAPS})(?![\w'’-])", 0.85),
    ("DOCTOR", rf"\b(?:SLP|PT|OT|RD|SW|CM|RN|NP|PCP|LCSW|MSW)[ ]\((?P<n>{TOK}(?:[ ]{TOK})?)\)", 0.8),
    ("PERSON", rf"\b(?:Fr|Rev|Msgr|Sgt|Cpl|Capt|Maj|Hon|Br)\.[ ](?P<t>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("PERSON", rf"\b(?i:caller|informant|historian|surrogate|notary|applicant|requestor|requester|signed)[ ]?:?[ ](?P<m>{FULL})", 0.84),
    ("PATIENT", rf"\b(?i:as you(?: may)? know[ ]?,|seeing|referring)[ ](?:(?:Mr|Mrs|Ms)\.[ ])?(?P<m>{TOK}(?:[ ]|[ ]?\n){TOK})(?=[ ](?:has|is|was|had|who|for|with|a)\b|[,.])", 0.82),
    ("PATIENT", rf"\b(?:RE|Re|Patient|Name)[ ]?:[ ](?P<v>(?=[^\n]{{0,24}}[A-Za-z][01][a-z])[{_UP}][{_LO}01]{{2,20}}[ ][{_UP}][{_LO}01]{{2,20}})(?!\w)", 0.8),      # text recognition
    ("PATIENT", rf"(?:^|(?<=[.!?;,\n][ ])|(?<=\n))(?P<n>{TOK})[ ]in[ ](?:(?i:rm|room|bed)[ ]?)?\d{{1,4}}[A-Za-z]?[ ](?:is|was|needs|wants|has|asking|still|keeps|wont|refus)", 0.84),
    ("PATIENT", rf"\bI,[ ](?P<m>{FULL}),[ ][a-z]", 0.86),
    ("PATIENT", rf"\b(?i:man|woman|male|female|boy|girl|gentleman|lady|patient|infant|child)(?:,|[ ]named)[ ](?P<m>{FULL})(?=[ ]?[,.;(])", 0.84),
    ("PATIENT", rf"\b(?:FW|Fwd|RE|Re|Subject)[ ]?:[ ](?P<n>(?!(?:Vitamin|Hepatitis|Hep|Factor|Type|Stage|Protein|Group|Grade|Class|Strep|Influenza|Part|Plan|Schedule|Room|Unit|Option|Section)[ ]){TOK}[ ][A-Z])\.?(?=[ ]?(?:[-–,(:]|\n|$))", 0.8),
    ("DOCTOR", rf"\b(?:Attg|Atg|Prov|Hosp|Cons)\b[.:]?[ ](?P<t>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("DOCTOR", r"(?<![\w.])(?P<v>[a-z]\.[ ]?[a-z][a-z'-]{2,20})[ ](?:rn|lpn|np|md|pa|cna|pharmd|rph|lcsw)\b", 0.85),
    ("DOCTOR", r"(?:^|(?<=[.;\n][ ])|(?<=\n))(?P<n>[A-Za-z][a-z'-]{2,20})[ ]from[ ](?:lab|pharmacy|radiology|dietary|transport|pt|ot|case management|social work|blood bank|the (?:lab|pharmacy|unit|floor))[ ](?:says|said|called|calling|states|reports|is)\b", 0.8),
    ("DOCTOR", rf"\b(?i:ortho|cards|neuro|nsgy|surgery|gi|gyn|ob|psych|renal|id|pulm|heme|onc|uro|ent|optho|derm|plastics|vascular|anesthesia|resp|rt)[ ](?P<n>{TOK})[ ](?:coming|aware|paged|consulted|notified|at bedside|here|will|to see|saw)\b", 0.8),
    ("PATIENT", rf"(?:^|(?<=\n)|(?<=[.;][ ]))[ \t]*(?P<n>{TOK}(?:{_MORE}){{0,2}})[ ]\((?i:they|she|he|ze|xe)/", 0.86),
    ("PATIENT", rf"\b(?i:bed|rm|room|hall|bay|pod)[ ]?#?(?:\d{{1,4}}[A-Za-z]?|[A-Z])[ :,-]{{1,3}}(?P<n>{TOK}(?:-{TOK})?)(?=[ ](?:[A-Z]{{2,6}}\b|\d|[a-z]))", 0.2),       # a bed board: asked about
    ("PATIENT", rf"\b(?P<m>{FULL})['’]s[ ](?i:{KIN}|chart|appointment|appt|records?|labs?|results|refill|visit|surgery|discharge|admission)\b", 0.84),
    ("PATIENT", rf"{_START}(?P<v>{TOK}[ ][\"“'(]{TOK}[\"”')][ ]{TOK}(?:-{TOK})?)", 0.85),                       # 'Priyanka "Pri" Venkat'
    ("PATIENT", rf"(?m)^[ \t]*(?P<m>{CAPS}(?:[ ][A-Z]\.?)?(?:[ ]{CAPS}){{1,2}}|{FULL})[ \t]*\n[ \t]*(?i:id|dob|mrn|member|acct|account|ssn)[ \t#]*(?:no\.?|number|id)?[ \t]*:", 0.8),
    ("PATIENT", rf"\b(?P<m>{FULL}|{CAPS}(?:[ ](?:[A-Z]\.?|{CAPS})){{1,3}})[ ]vs?\.?[ ](?=[A-Z])", 0.8),              # a court case
    ("ORGANIZATION", rf"\b(?:{FULL}|{CAPS}(?:[ ](?:[A-Z]\.?|{CAPS})){{1,3}})[ ]v(?:s?\.)[ ](?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}}\.?)", 0.75),
    ("PATIENT", rf"\b(?i:ref\s?erring|refer|introducing|introduce)[ ](?P<n>{TOK})(?=,?[ ]who\b)", 0.85),
    ("PERSON", rf"(?:(?<=[\t|])[ ]?(?P<m>{SURNAME_FIRST})(?=[ ]?(?:[\t|\n]|$))|(?:^|(?<=\n))(?P<m2>{SURNAME_FIRST})(?=[ ]?[\t|]))", 0.8),      # a cell of a table
    # a first name alone, where the words around it say that a person is meant
    ("PERSON", rf"\b(?i:call|contact|ask|page|text|email|e-mail|notify|remind|reach)[ ](?P<n>{TOK})(?=[ ](?:our|my|your|from|if|who|with any|in (?:the|our|my)|at (?:my|our|his|her|this|\(?\+?\d)|to (?:call|ask|see|check|come|schedule|confirm))\b)", 0.84),
    ("PERSON", rf"\b(?i:cbt|dbt|psychotherapy|therapy|counseling|sessions?|appts?|appointments?|f/u|follow[- ]?up|visits?|spoke|talked|met|meeting|discussed|seen|sees|engaged|rtc|trip|dinner|lunch)\b"
               rf"[^.;:\n]{{0,24}}?[ ](?:w/|with)[ ]?(?P<n>{TOK})(?=[ ]?(?:[,.;)\n]|$))", 0.84),
    ("PERSON", rf"\b(?:w/|with|by|from|to|see)[ ](?:me|myself|us)[ ](?:or|and)[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("PERSON", rf"{_START}(?P<n>{TOK}(?:{_MORE}){{0,2}})[ ]from[ ][^.;\n]{{2,40}}?[ ](?:called|calling|calls|states|stated|requests|requesting|asking|returned|left a)\b", 0.84),
    ("PERSON", rf"\b[Nn]amed[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.82),
    # relatives and other people around the patient
    ("PERSON", rf"\b(?i:father|mother|parents?|fob|mob)[ ]of[ ](?i:the[ ])?(?i:baby|child|infant|patient|pt)[ ]?[,:]?[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("PERSON", rf"\b(?i:{KIN})(?:'s name is|[ ]*,?[ ](?i:named|called|name is|is named)|[ ]*[,:(])[ ]?(?:(?:Mr|Mrs|Ms|Miss|Dr)\.?[ ])?(?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.86),
    ("PERSON", rf"\b(?i:{KIN})[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.85),
    ("PERSON", rf"{_START}(?P<n>{TOK}(?:{_MORE}){{0,2}})[ ]\((?i:(?:(?:pt|patient)(?:'s|s)?|his|her|their|the)[ ])?(?i:{KIN}|{_ROLE_IN_BRACKETS})\b", 0.86),
    ("PERSON", rf"\((?P<n>{TOK}(?:{_MORE}){{0,2}}),[ ](?i:(?:pt's|patient's|his|her|their)[ ])?(?i:{KIN})\b", 0.86),
    ("PERSON", rf"\b(?:{KIN.upper().replace('(?:STEP|GRAND|GOD|FOSTER |HALF[- ])?', '(?:STEP|GRAND)?')})[ ](?P<c>{CAPS}(?:[ ]{CAPS})?)", 0.85),
    ("PERSON", rf"\b(?i:married to|divorced?(?: from)?|separated from|engaged to|dating|widow(?:er)? of|lives? with|living with|stays? with|cared for by|raised by|"
               rf"looking for|asking for|asked for|goes by)[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.8),
    ("PATIENT", rf"\b(?i:subscriber|guarantor|insured|policy ?holder|beneficiary|employee|student|resident|client|enrollee|veteran|decedent|proband|patient|pt)[ ]:?[ ]?(?P<m>{FULL})", 0.85),
    ("PATIENT", rf"\b(?i:summary|records?|request|results?|referral|appointment|visit|chart|labs?|refill|form|letter|instructions|prescription|rx|authorization|denial|appeal|"
                rf"care|dictating|dictation|report)[^.;:\n]{{0,24}}?[ ](?:for|on|of|re)[ ](?P<m>{FULL})(?=[ ]?(?:[(,.;:\n]|$|\b(?:date|dob|who|is|was|seen|today)\b))", 0.82),
    ("PERSON", rf"{_START}(?P<n>{TOK}(?:{_MORE}){{0,2}}),[ ](?i:my|our|his|her|their|(?:the[ ])?(?:patient|pt)(?:['’]?s))[ ](?i:(?:older|younger|adult|eldest|oldest|youngest)[ ])?(?i:{KIN})\b", 0.86),
    ("PATIENT", rf"{_START}(?P<n>{TOK}(?:{_MORE}){{0,2}})[ ](?:is|was)[ ]an?[ ](?:[a-z-]{{2,16}}[ ]){{0,3}}\d{{1,3}}[ -]?(?:yo\b|y/?o\b|y\.o\.|[MF]\b|yr|year)", 0.86),
    ("PATIENT", r"\b(?:this is|my name is|name is|its|it's)[ ](?P<n>[a-z][a-z'-]{1,20}[ ][a-z][a-z'-]{2,24})(?=,?[ ](?:um|uh|calling|date of birth|dob|again|born)\b)", 0.86),
    ("PATIENT", rf"\b(?i:re|regarding|patient|pt|name)[ ]?:?[ ](?P<m>{SURNAME_FIRST}|{CAPS},[ ]{CAPS}(?:[ ][A-Z]\.?)?)", 0.86),
    ("PATIENT", rf"\b(?:RE|Re|Regarding)[ ]?:[ ](?P<m>{FULL}|{CAPS}(?:[ ](?:[A-Z]\.?|{CAPS})){{1,3}})", 0.86),
    ("PATIENT", rf"\b(?i:(?:legal|full|maiden|preferred|birth|given|patient's|patient’s|pt's|his|her|their|states|my) name)(?:,|[ ]is|[ ]was|:)?[ ][\"“]?(?P<n>{TOK}(?:{_MORE}){{0,3}})", 0.86),
    ("PERSON", rf"(?m)^[ \t>]*(?P<m>{FULL})[ ]{{1,4}}\[?\d{{1,2}}:\d{{2}}(?!\d)", 0.86),                                # a line of a chat
    ("PERSON", rf"(?m)^[ \t]*(?P<m>{FULL})[ ]\|[ ]?(?=\d{{1,3}}[ ]?(?:y|[MF]\b)|(?i:dob|mrn|seen|age)\b)", 0.84),
    ("PATIENT", rf"{_START}(?P<t>{FULL}|{SURNAME_FIRST})[ ]?[,(][ ]?\(?(?:G\d|(?i:dob|d\.o\.b\.?|born|mrn|mr#|age|aged)\b|\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{2,4}}|\d{{1,3}}[ -]?(?:[MF]\b|yo\b|y/o\b|y\.[ ]?o\.)|\d{{2,3}}(?=,[ ][a-z]))", 0.86),
    ("PATIENT", r"\b(?i:pt|patient)[ ](?P<n>[a-z][a-z'-]{1,20}[ ][a-z][a-z'-]{2,24})(?=[ ,(]{1,3}(?i:dob|d\.o\.b|mrn|aged?\b|\d{1,3}[ -]?(?:yo|y/o|f|m)\b))", 0.86),
    # a patient in a list: "3. Farah, H. - 91yo", "Rm 308A Deshpande 67F", "Bed 4: Okafor"
    ("PATIENT", rf"(?m)^[ \t]*\d{{3,4}}(?:-\d|[A-Z])?[ ]+(?P<n>{TOK}(?:-{TOK})?,[ ]{TOK})(?=[ ,]+(?:s/p|POD|PPD|HD|\d{{1,3}}[ ]?(?:[MF]\b|yo\b|y/o)|[MF]\b))", 0.86),     # a bed board: "504 Bui, Hoa s/p Whipple"
    ("PATIENT", rf"(?m)^[ \t]*(?:\(?\d{{1,3}}[.):]{{1,2}}[ \t]*|[-*•][ \t]*|(?i:rm|room|bed)\.?[ \t]*#?\d{{1,4}}[A-Za-z]?[ \t]*[:,.–-]?[ \t]+)?(?P<n>{TOK}(?:-{TOK})?,[ ][A-Z]\.?(?:[ ]?[A-Z]\.)?)(?=[ \t]*(?:[-–:(]|,?[ ]?\d{{1,3}}|,[ ]))", 0.86),
    ("PATIENT", rf"(?m)(?:^[ \t]*(?:\(?\d{{1,3}}[.):]{{1,2}}[ \t]*|[-*•][ \t]*)?|(?i:\b(?:rm|room|bed)\.?[ \t]*#?\d{{1,4}}[A-Za-z]?[ \t]*[:,.–-]?[ \t]+))(?P<n>{SURNAME_FIRST}|{TOK}(?:{_MORE}){{0,2}})"
                rf"(?=[ \t]*[-–,(]{{0,2}}[ \t]*\d{{1,3}}[ \t-]?(?:yo\b|y/?o\b|y\.o\.|[MF]\b|yr|year))", 0.86),
    ("PATIENT", rf"\b(?:(?i:baby (?:boy|girl)|infant (?:boy|girl)|newborn|twin [ab12])|BB|BG)[ ](?P<n>{TOK})", 0.86),
    ("PATIENT", rf"\b(?i:label(?:l)?ed|marked|designated)\b[^\n\"“]{{0,40}}[\"“](?P<n>{SURNAME_FIRST}|{FULL})(?=[\"”,;])", 0.86),
    # the line above a street, and the one before a record number: "KHANH LE   MRN 1191230"
    ("HOSPITAL", rf"\A[ \t]*(?P<f>{_NAME_WORD}(?:[ ]{_NAME_WORD}){{1,4}})[ \t]*\n[ \t]*\d{{1,6}}[A-Z]?[ ]+(?:[\w'’.-]{{1,24}}[ ]+){{1,5}}(?:{_ROAD}(?![\w'’])|\d{{1,4}}\b)", 0.62),      # a letterhead
    ("PATIENT", rf"(?m)(?<=\n)[ \t]*(?P<m>{FULL}|{CAPS}(?:[ ](?:[A-Z]\.?|{CAPS})){{1,3}})[ \t]*\n[ \t]*(?:\d{{1,6}}[A-Z]?[ ]+(?:[\w'’.-]{{1,24}}[ ]+){{1,5}}{_ROAD}(?![\w'’])|P\.?[ ]?O\.?[ ]Box[ ]\d)", 0.6),
    ("PATIENT", rf"(?m)^[ \t]*(?P<m>{FULL}|{CAPS}(?:,?[ ](?:[A-Z]\.?|{CAPS})){{1,3}})(?=[ \t]{{2,12}}(?:(?i:mrn|mr#|dob|d\.o\.b)\b|\d{{1,3}}[ ]?[MF]\b))", 0.8),
    # greetings, signatures and the lines of an e-mail
    ("PERSON", rf"(?m)^[ \t>]*(?i:from|to|cc|bcc|attn|attention|author)[ \t]*:[ \t]*(?P<m>{SURNAME_FIRST}|{FULL})", 0.86),
    ("PERSON", rf"(?m)^[ \t>]*(?i:dear|hi|hello|hey|good morning|good afternoon)[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})(?=[ \t]*(?:[,:!\n-]|$))", 0.85),
    ("PERSON", rf"\b(?i:good (?:morning|afternoon|evening)|hi|hello|hey),?[ ](?P<n>{TOK})(?=[ ]?[,.!?\n])", 0.84),
    ("PERSON", rf"(?i:sincerely|regards|respectfully|thank you|thanks|cordially|take care|best wishes|warmly|thx)[ \t]*[,.!]?[ \t]*\n\s{{0,6}}(?P<n>{TOK}(?:{_MORE}){{0,3}})(?=[ \t]*(?:[,|\n]|$))", 0.85),
    ("PERSON", rf"\b(?i:my name is|name's)[ ](?P<n>{TOK}(?:{_MORE}){{0,2}})", 0.86),

    # numbers by their label
    ("ID", rf"\b(?i:order|reference|ref|confirmation|authori[sz]ation|auth|prior auth(?:orization)?|tracking|requisition|req|job|docket|case|ticket|file|incident|"
           rf"report|sample|barcode|employee|badge|document|control|referral|study|subject|participant|trial|transaction|receipt|record locator|passport|"
           rf"accession|acc|claim|encounter|csn|pa|specimen|call|dictation|note)\b(?:{_NO}{{1,3}}[ \t]*[:=]?|[ \t]*[:=])[ \t]*[\"(]?(?P<v>{_ID})", 0.86),
    ("ID", r"(?:\bid|(?<![a-z,][ ])\bID|\b(?i:id)[ ]?(?i:#|no\.?|number))[ \t]*[:#]?[ \t]*(?P<v>[A-Z]{0,3}\d{3,12}(?:[ -]\d{3,8}){0,3})(?![\w-])", 0.8),
    ("ID", r"\b(?i:auth|authorization|claim|ref|reference|case|confirmation|accession|order|path|student id|student|encounter|visit|specimen|requisition)\b\.?(?i:[ ](?:no|num)\.?|[ ]?#)?[ ]?:?[ ](?P<v>(?=[A-Z0-9-]{0,16}\d{3})[A-Z]{0,4}\d{0,4}-?\d{4,12})(?![\w/-])", 0.8),
    ("HEALTH_PLAN", rf"\b(?i:member|subscriber|policy|group)(?:{_NO}{{0,2}})[ \t]*:?[ \t]*(?P<v>[A-Z]{{0,4}}[ -]?\d{{3}}(?:[ -]\d{{2,4}}){{1,3}})(?![\w-])", 0.88),
    ("ID", rf"\b(?i:(?:id |wrist)?band|bracelet)(?:{_NO})?[ \t]*[:=]?[ \t]*(?P<v>\d{{5,12}})\b", 0.86),
    ("ID", rf"\b(?i:case|docket|cause|file)(?:{_NO})?[ \t]*[:=]?[ \t]*(?P<v>\d{{2,4}}-?[A-Z]{{1,4}}-?\d{{3,8}})\b", 0.88),
    ("ID", r"(?<!cpt )(?<!icd )(?<!CPT )(?<!ICD )(?<!-10 )(?<!hcpcs )(?<!HCPCS )(?<!billing )(?<!iagnosis )(?<!dx )(?<!Dx )\b(?i:code)[ ]?:?[ ](?P<v>(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z][A-Z0-9]*[A-Z])[A-Z0-9]{6,12})\b", 0.82),
    ("ID", r"\b(?i:badge|locker|label|sticker|wristband|grp|conf|confirmation|booking|ref|reference|serial|policy|chart|file|account)[ \t]?[:#]?[ \t]?(?P<v>(?=[A-Z0-9-]{0,14}\d)(?=[A-Z0-9]*[A-Z\d-][A-Z0-9-]*\d[A-Z0-9-]*[A-Z\d-])[A-Z0-9]{1,8}(?:-?[A-Z0-9]{2,8}){1,3})(?![\w-])", 0.82),
    ("HEALTH_PLAN", r"\b(?i:policy|member|subscriber|insurance|plan)[ \t]?[:#]?[ \t]?(?P<v>[A-Z]{1,4}[ ]\d{3,5}(?:[ ]\d{2,5}){1,2})(?![\w-])", 0.88),
    # a word that names a record, an account or a thing and its number, with no colon between them: "Chart ref
    # ZQ-77310", "claim WC 26 00417", "Our ref JS/kl/44718". A short bare number after one is asked about.
    ("ID", rf"\b(?i:{_RECORD_WORD})\b\.?(?:[ ](?i:no|nos|num|number|nbr|id|ref|code)\b\.?){{0,2}}[ ]?[:#=]{{0,2}}[ ]?(?P<v>(?!{_DATE_SHAPE})(?=(?:[A-Za-z/:.-]{{0,6}}\d){{4}})"
           r"[A-Z0-9][A-Z0-9]{0,15}(?:[-/.:][A-Za-z0-9]{1,14}){0,4})(?![\w-]|[.,]\d|[ ]?%)", 0.76),
    ("ID", rf"\b(?i:{_RECORD_WORD})\b\.?(?:[ ](?i:no|num|number|id|ref|code)\b\.?){{0,2}}[ ]?[:#=]{{0,2}}[ ]?(?P<v>(?:[A-Z]{{1,4}}\d{{0,6}}[ ]\d{{2,6}}(?:[ ]\d{{2,7}}){{0,3}}|\d{{3,5}}(?:[ ]\d{{3,7}}){{1,4}}|\d{{2}}(?:[ ]\d{{2}}){{2,4}}))"
           r"(?![\w-]|[.,/]\d|[ ]?(?:mg|mcg|ml|mL|units?|%|x)\b)", 0.82),
    # numbers nothing labels: long ones, and codes made of parts ("SP-26-01177", "2026-04471"); telephone and
    # social security numbers, dates, ZIP codes and ranges have rules of their own
    ("ID", r"(?<![\w.,/$#+:-])(?<!PMID )(?<!PMCID )(?<!ISBN )(?<!doi )\d{7,14}(?![\w/%-]|[.,]\d)(?![ ]?(?:units?|mg|mcg|ml|mL|IU|copies|cells|CFU|/))", 0.55),
    ("ID", r"(?<![\w/&])#\d{4,12}(?![\w-])", 0.6),
    ("ID", r"(?<![\w./:#-])(?!\d{1,4}-\d{1,2}-\d{1,4}(?![\w-]))(?!\d{3}-(?:\d{3}-)?\d{4}(?![\w-]))(?!1-\d{3}-)(?!\d{3}-\d{2}-\d{4}(?![\w-]))(?!\d{5}-\d{4}(?![\w-]))(?!\d{1,4}-\d{1,4}(?![\w-]))"
           r"(?!(?:COVID|CA|HLA|IL|PMC|NCT|ICD|SARS)-)(?=(?:[A-Z-]{0,8}\d){5})[A-Z0-9]{1,10}(?:-[A-Z0-9]{1,10}){1,3}(?![\w-])", 0.55),
    ("ID", rf"\b(?i:case|docket|cause|file)(?:{_NO}){{0,2}}[ \t]*[:=]?[ \t]*(?P<v>\d{{2}}[ -]?[A-Z]{{1,4}}[ -]?\d{{3,8}})\b", 0.88),
    ("LICENSE", rf"\b(?i:provider|prescriber|registration|reg)(?:{_NO}){{1,2}}[ \t]*[:=]?[ \t]*(?P<v>{_ID})", 0.9),
    ("VEHICLE", r"\b(?i:plates?|tag|license plate|rego)[ \t]*[:#]?[ \t]*(?P<v>(?=[A-Z0-9 -]{0,8}\d)[A-Z0-9]{2,4}[ -]?[A-Z0-9]{2,4})(?![\w-])", 0.92),
    ("PHONE", r"\b(?i:(?:zero|oh|o|one|two|three|four|five|six|seven|eight|nine)(?:[ ,-]{1,2}|[ ]?\.[ ]?)){6,14}(?i:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b", 0.85),
    ("ZIP", r"\b(?:NSW|VIC|QLD|TAS|ACT|SA|WA|NT)[ \t]{1,4}(?P<v>\d{4})(?!\d)", 0.85),
    ("ZIP", r"(?<![\w-])(?:[A-Z]{1,2}\d[A-Z\d]?[ ]\d[ABD-HJLNP-UW-Z]{2})(?![\w-])", 0.75),                                 # a British postcode
    ("ID", r"(?<!\w)1Z[A-Z0-9]{16}(?!\w)", 0.95),
    ("VEHICLE", r"(?<!\w)(?=[A-Z0-9]{0,16}[A-Z])(?=(?:[A-Z]{0,12}\d){5})[A-HJ-NPR-Z0-9]{17}(?!\w)", 0.9),
    ("VEHICLE", r"(?<!\w)(?P<v>(?=[A-Z0-9 -]{0,8}\d)[A-Z0-9]{2,4}[ -]?[A-Z0-9]{3,4})[ ](?i:(?:license )?plates?)\b", 0.85),
    ("MRN", rf"(?m)^[ \t]*{CAPS},[ ]{CAPS}(?:[ ][A-Z]\.?)?[ \t]+#[ ]?(?P<v>{_ID})", 0.92),                           # "LEWIS, TAYLOR  #HX9114867"
    ("MRN", rf"\b(?i:med(?:ical)?\.?[ ]rec(?:ord)?s?\.?|m\.r\.|hospital|unit)(?:{_NO}{{1,3}})[ \t]*[:=]?[ \t]*(?P<v>{_ID})", 0.95),
    ("SSN", r"\b(?i:sin|social insurance(?: (?:no\.?|number))?)[ \t]*[#:]?[ \t]*(?P<v>\d{3}[ -]?\d{3}[ -]?\d{3})\b", 0.95),
    ("SSN", r"\b(?i:ssn|ss#|social(?: security)?(?: number| no\.?)?)[^\n\d]{0,24}?(?i:ending(?: in| with)?|last (?:4|four)(?: digits)?(?: of)?)[ \t:#]*(?P<v>\d{4})\b", 0.92),
    ("SSN", r"\b(?i:ssn|ss#|social security(?: (?:number|no\.?|#))?)[ \t]*[:#]?[ \t]*(?P<v>\d{3}[ .]\d{2}[ .]\d{4})\b", 0.95),
    ("LICENSE", rf"\b(?i:dl|driver'?s? licen[sc]e)(?:{_NO}{{0,2}})[ \t]*[:=]?[ \t]*(?P<v>{_ID})", 0.92),
    ("SSN", r"(?<![\w*])[xX*#•]{3}[- ]?[xX*#•]{2}[- ]?(?P<v>\d{4})\b", 0.92),
    ("ACCOUNT", r"\b(?i:card|visa|mastercard|amex|discover|checking|savings|account|acct)\b[^\n.\d]{0,20}?(?i:ending(?: in| with)?|last (?:4|four))[ \t:#]*(?P<v>\d{4})\b", 0.88),
    ("HEALTH_PLAN", rf"\b(?i:ohip|phn|hcn|ramq|nam|ahc(?:ip)?(?: phn)?|mhsc|msp|health ?card|health insurance(?: card)?|medicare|mbi)(?:{_NO}{{0,3}})[ \t]*[:=]?[ \t]*"
                    r"(?P<v>[A-Z]{0,4}[ -]?\d{3,5}[ -]\d{3,4}(?:[ -]\d{2,4})?(?:[ -]?[A-Z]{2})?|[1-9][A-Z][A-Z0-9]\d-?[A-Z][A-Z0-9]\d-?[A-Z]{2}\d{2}|\d{9,10}(?:[ -]?[A-Z]{2})?)(?![\w-])", 0.95),
    ("HEALTH_PLAN", r"(?<![\w-])[1-9][A-Z][A-Z0-9]\d-?[A-Z][A-Z0-9]\d-?[A-Z]{2}\d{2}(?![\w-])", 0.85),
    ("HEALTH_PLAN", rf"\b(?:PCN|BIN|GRP|Grp|Group)[ :#]{{1,3}}[\w-]{{2,14}},?[ ]+(?:Member[ ])?ID[ :#]{{1,3}}(?P<v>{_ID})", 0.92),
    ("HEALTH_PLAN", r"(?<![\w-])[A-Z]{4}[ ]\d{4}[ ]\d{4}(?![\w-])", 0.85),
    ("LICENSE", rf"\b(?i:cpso|clia|upin|cno|cps[abms]|cmq|lic|license|licence|registration)(?:{_NO}{{0,2}})\.?[ \t]*[:=]?[ \t]*#?[ \t]*(?P<v>{_ID})", 0.92),
    ("LICENSE", r"(?<![\w-])\d{2}D\d{7}(?![\w-])", 0.85),                                                      # CLIA laboratory number
    ("DEVICE", r"\(01\)\d{14}(?:\(\d{2}\)[A-Za-z0-9-]{1,20}){0,4}", 0.95),                                       # UDI of a device
    ("PHONE", r"\b(?i:call|phone|ph|tel|pager|pgr|beeper|cell|ext|home|work|office|voicemail|vm|direct|line|at|callback|contact)\b\.?[ \t]*[:#]?[ \t]*(?P<v>\d{3}[-.]\d{4})(?![-\d.])(?![ \t]*(?:ml|mL|mg|units))", 0.8),
    ("ID", r"\b(?i:ext|extension)\b\.?[ ]?#?[ ]?(?P<v>\d{3,6})(?![\w-])|(?<![\w-])[xX]\d{4,5}(?![\w-])", 0.8),                                                             # an extension
    ("PHONE", r"(?<![\w+])\+\d{1,3}[ .-]?\(?\d{1,4}\)?(?:[ .-]?\d{2,4}){2,4}(?!\d)", 0.85),
    ("LOCATION", r"(?<![\w-])[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z][ -]?\d[ABCEGHJ-NPRSTV-Z]\d(?![\w-])", 0.9),    # Canadian postal code
    ("ZIP", rf"\b(?:{_STATES}),?[ ](?P<v>\d{{5}}(?:-\d{{4}})?)(?![\w-])", 0.9),

    # streets the first rules do not reach: "418 SE 14th Street", "12 County Road 9", "on Old Mill Road", "Apt 4B"
    ("STREET", rf"(?<![\w.])\d{{1,6}}[A-Z]?[ ]+{_DIRECTION}?(?:(?:\d{{1,3}}(?:st|nd|rd|th|ST|ND|RD|TH)|[{_UP}][\w'’.-]{{0,24}})[ ]+){{1,5}}{_ROAD}(?![\w'’]){_UNIT}", 0.88),
    ("STREET", rf"(?<![\w.])\d{{1,6}}[ ]+{_DIRECTION}?(?:County Road|County Rd|State Route|State Road|State Highway|Highway|Hwy|Route|Rte|Rt|Interstate|US|CR|SR|RR|FM)\.?[ ]?#?\d{{1,5}}[A-Z]?\b{_UNIT}", 0.88),
    ("STREET", rf"(?<![\w.])\d{{1,6}}[ ]+(?:Avenue[ ][A-Z]|{_DIRECTION}?Broadway)\b{_UNIT}", 0.88),
    ("STREET", rf"\b(?i:on|at|near|off|lives|corner of|along)[ ](?P<v>{_DIRECTION}?(?:(?:\d{{1,3}}(?:st|nd|rd|th)|[{_UP}][{_LO}'’-]{{1,24}})[ ]){{1,4}}"
               r"(?:Street|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Highway|Hwy|Parkway|Pkwy|Court|Trail|Terrace|Circle|Cir|St|Ct|Dr(?=[ ](?:in|at|near|and)\b|[,.;\n]|$))\b(?!\.[ ]?[A-Z][a-z]+(?:'s)?[ ](?:Hospital|Medical|Church|School)))", 0.82),
    ("STREET", r"\b(?i:on|at|near|off)[ ](?P<v>(?:County Road|County Rd|State Route|State Road|Highway|Hwy|Route|Rte)[ ]?\d{1,4}[A-Z]?)\b", 0.8),
    ("STREET", r"\b(?:on|at|off|near)[ ](?P<v>(?!(?:the|a|an|this|that|his|her|my|our|your|each|main side of)\b)(?:\d{1,5}[ ])?(?:(?!of\b|the\b)[a-z0-9'-]{2,20}[ ]){1,3}(?:street|avenue|road|boulevard|lane|drive|highway|parkway|court|terrace))\b", 0.8),
    ("STREET", r"\b(?i:apt|apartment|suite|ste)\b\.?[ \t]*#?[ \t]*\d{1,5}[A-Za-z]?(?![\w-])", 0.75),
    ("STREET", r"\b(?i:rr|rural route)[ ]?#?\d{1,3},?[ ]+(?i:box)[ ]\d{1,6}\b", 0.88),
    ("STREET", r"\b(?i:on|at|near|off)[ ](?P<v>Avenue[ ][A-Z])\b", 0.8),
    ("STREET", rf"(?<![\w.])\d{{1,6}}[ ](?:{TOK}[ ]){{1,3}}{ROAD_MORE}"
               rf"(?={_UNIT},?[ ]+{PLACE},?[ ]{_STATE_CODES}[ ]\d{{5}}|[ ]*\n[ \t]*{PLACE}[ ]?,)", 0.86),
    ("STREET", rf"\b(?i:at|on|near|corner of|by)[ ](?P<v>(?:\d{{1,3}}(?:st|nd|rd|th)(?:[ ]{_ROAD})?[ ](?:and|&)[ ]{TOK}(?:[ ]{_ROAD})?|{TOK}(?:[ ]{_ROAD})?[ ](?:and|&)[ ]\d{{1,3}}(?:st|nd|rd|th)(?:[ ]{_ROAD})?|{TOK}[ ]{_ROAD}[ ](?:and|&)[ ]{TOK}))(?![\w'’-])", 0.8),
    ("STREET", r"(?<![\w.])\d{2,6}[ ](?:Main|Elm|Oak|Maple|Pine|Cedar|Walnut|Washington|Lincoln|Church|Park)(?=[ ]*(?:[,.;\n]|$))", 0.6),
    ("STREET", rf"(?<![\w.])\d{{1,6}}[ ]{_DIRECTION}{TOK}(?:[ ]{TOK})?(?=,?[ ](?i:ste|suite|apt|unit|fl|floor|#))", 0.85),
    # towns: before a state or a province, and after a verb of living or travelling
    ("CITY", rf"(?<![\w'’.-])(?P<v>{PLACE})[ ]?,[ ]?(?:{_STATE_CODES}|{_STATES}|{_PROVINCES})(?![\w'’-])", 0.82),
    ("CITY", rf"(?<=[ ]){_ROAD}{_UNIT}\.?,?[ ](?P<p>{PLACE})[ ]{_STATE_CODES}[ ]\d{{5}}(?!\d)", 0.86),
    ("CITY", rf"(?<![\w'’.-])(?P<p>{PLACE})[ ]{_STATE_CODES}[ ]\d{{5}}(?!\d)", 0.78),
    ("CITY", rf"\b(?i:near|outside(?: of)?|(?:north|south|east|west|out|town|city|village|borough|suburb) of|(?:hours?|hrs?|minutes?|mins?|miles?|km)[ ](?:away[ ])?(?:from|outside|north of|south of|east of|west of)|"
             rf"back (?:in|to|from)|visit(?:ing|ed|s)?|fl(?:y|ew|ying|ies)[ ](?:in[ ])?(?:to|from)|trip to|up in|down in|over in|out in|"
             rf"(?:summers?|winters?|vacation(?:s|ing)?|home|house|cabin|cottage|ranch|farm|camp|jail|prison|job|stays?|staying|{KIN})[ ]in)[ ](?i:the[ ])?(?P<p>{PLACE})(?![\w'’-])", 0.7),
    ("CITY", rf"(?<![\w'’.-])(?P<p>{PLACE})[ ](?:native|jail)\b", 0.65),
    ("CITY", rf"\b[Aa]n?[ ](?P<p>{PLACE})[ ](?:resident|native)\b(?![ ]physician)", 0.65),
    ("CITY", rf"\b(?:from|in)[ ](?P<p>{PLACE})(?=[ ]?(?:[.,;:)\n]|$)|[ ](?:by|on|to|for|with|and|since|last|yesterday|today|where|when|who|but|after|before)\b)", 0.2),      # asked about, when no detector knows it
    ("LOCATION", rf"\b(?P<v>{CAPS}(?:[ ]{CAPS})?[ ]COUNTY)(?![\w-]|[ ](?:HOSPITAL|CLINIC|MEDICAL|HEALTH|SCHOOL|GENERAL))", 0.7),
    ("LOCATION", rf"(?<![\w'’.-])(?P<v>(?:{_PLACE_WORD}[ ]){{1,3}}(?:Nation|Reservation|Rancheria|Township|Twp|Island|County))(?![\w'’-]|[ ](?i:hospital|clinic|medical|health|school|general|jail|library))", 0.7),
    ("ZIP", r"(?<![\w-])(?P<v>\d{5})[ ](?:area|zip)\b", 0.8),
    ("CITY", rf"(?<=[ ]){_ROAD}\.?[ ]in[ ](?P<p>{PLACE})(?![\w'’-])", 0.8),
    ("CITY", rf"\b(?i:lives?|lived|living|resides?|residing|grew up|raised|born|moved|relocated|moving|travell?(?:ed|ing|s)|drove|drives|driving|flew|commutes?|commuting|"
             rf"visiting|(?:is|was|originally|comes?|came|coming|family|all the way|transferred|woman|man|female|male|lady|gentleman))[ ](?i:(?:alone|back|here|down|up|over|permanently|currently|independently|out|in|with [a-z ]{{2,24}}))?[ ]?"
             rf"(?i:in|to|from|near|outside(?: of)?)[ ](?:the[ ])?(?P<p>{PLACE})(?![\w'’-])", 0.72),
    ("CITY", rf"\b[A-Z][a-z'’]+[ ]in[ ](?P<p>{PLACE})(?=[.,;)\n]|$|[ ](?:on|and|called|re|for|with)\b)", 0.6),
    ("CITY", rf"\b(?i:en route|on (?:his|her|their|the) way|here|up|down|over|in|all the way|driving|flying|traveled|bused)[ ](?i:in[ ])?from[ ](?P<p>{PLACE})(?![\w'’-])", 0.7),
    ("CITY", rf"\b(?:Hospital|Clinic|Center|Laboratory|Pharmacy|Associates|Rehab|Home|Living|School|Health|Care|Hospice|Manor|Village|Institute),[ ](?P<p>{PLACE})(?=[ ]?(?:[.;\n]|$|,[ ](?:in|on|for)\b))", 0.75),
    ("CITY", rf"(?:^|(?<=[:.;][ ]))[Ff]rom[ ](?P<p>{PLACE})(?=[,.;]|$)", 0.65),
    ("CITY", rf"\b(?:LIVES|RESIDES|LIVING|RESIDING|BORN|MOVED|RELOCATED|RAISED)[ ](?:ALONE[ ]|BACK[ ])?(?:IN|TO|FROM|NEAR)[ ](?P<p>(?:(?:ST|MT|FT)\.[ ])?{CAPS}(?:[ ]{CAPS}){{0,2}}?)"
             r"(?=[ ](?:WITH|AND|IN|ON|SINCE|ALONE|BUT|WHERE|WHO|FOR|AT)\b|[.,;\n]|$)", 0.75),
    ("CITY", rf"\b(?P<p>{_PLACE_WORD}(?:[ ]{_PLACE_WORD})?)[ ](?:PD|Police|FD|Fire Dep(?:artmen)?t|Sheriff)\b", 0.75),
    ("CITY", rf"(?<=[ ,\n])(?P<p>{PLACE})[ ](?:WA|TX|NY|FL|OH|MN|WI|NJ|NM|NV|KY|TN|KS|ND|WV|WY|VT|NH|RI|AZ|AK|IL|MT|IA|GA|UT)(?=[.,;)\n]|$)", 0.7),      # codes with no other meaning
    ("CITY", rf",[ ]?(?:{CREDENTIAL}),[ ](?P<p>{PLACE})(?=\.[ ][{_UP}]|\n|\.?$)", 0.62),
    ("CITY", rf"(?<!\w)(?:#[ ]?\d{{2,5}}|CVS|Walgreens|Walmart|Costco|Kroger|Publix|Safeway|Rite Aid|pharmacy|clinic|hospital|store|plant|warehouse|Avenue[ ][A-Z])[ ]in[ ](?P<p>{PLACE})(?![\w'’-])", 0.75),
    # facilities, care homes, schools and employers
    ("ORGANIZATION", rf"\b(?i:fell|fall|slipped|injured|collapsed|burned|incident|accident)\b[^.;:\n]{{0,24}}?[ ]at[ ](?i:the[ ])?(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}})(?![\w-])", 0.7),
    ("ORGANIZATION", rf"\b(?i:lives|lived|resides|resided|living|residing|stays|staying|resident)[ ](?:at|of)[ ](?i:the[ ])?(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,3}})(?![\w-])", 0.7),
    ("ORGANIZATION", rf"(?m)^[ \t]*(?:TO|To|FROM|From)[ ]?:[ ]+(?!Whom|WHOM)(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{1,4}})(?=[ \t]{{2}}|[ \t]*(?:\n|$))", 0.55),
    ("HOSPITAL", rf"\b(?:Hôpital|Hospital|Centre [Hh]ospitalier|Clinique|CLSC|Clínica|Centro M[ée]dico)[ ](?:(?:de la|de|du|des|San|Santa|St|Ste|Sainte?|Saint)[ -])?{TOK}(?:[ ]{TOK})?(?![\w'’-])", 0.7),
    ("HOSPITAL", rf"\b(?i:hospitali[sz]ed|admitted|discharged|released|transferred|treated|delivered|surgery|eval|evaluation|evaluated|work-?up|records|films|x-?rays?|xr|imaging|mri|ct|followed|"
                 rf"seen|visit|T&A|surgery done|operated)[^.;:\n]{{0,16}}?[ ](?:at|from)[ ](?i:the[ ])?(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}})(?![\w-])", 0.7),
    ("HOSPITAL", r"\b(?i:transport(?:ed)?|transfer(?:red)?|admitted|hospitali[sz]ed|eval(?:uat(?:ed|ion))?|surgery|records|followed|care)[ ](?:to|at|from)[ ](?P<a>[A-Z]{3,5})(?![\w/&'’-])", 0.7),
    ("ORGANIZATION", rf"(?<![\w'’&.-])(?P<f>(?:{_NAME_WORD}(?:[ ]{_CONNECTOR}){{0,1}}[ ]){{1,4}}{_COMPANY})(?![\w-])", 0.75),
    ("ORGANIZATION", rf"\b(?i:employer|school|pharmacy|facility|company|agency|workplace|nursing home|daycare|place of (?:employment|work))(?i:[ ]name)?[ ]?:[ ]*"
                     rf"(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,5}}(?:[ ]K-\d{{1,2}})?)(?![\w-])", 0.85),
    ("ORGANIZATION", rf"\b(?i:teaches|taught|studies|volunteers|works|worked)[^.;:\n]{{0,24}}?[ ](?:at|for)[ ](?i:the[ ])?(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}})(?![\w-])", 0.76),
    ("HOSPITAL", rf"(?<![\w'’&.-])(?P<f>(?:{_NAME_WORD}(?:[ ]{_CONNECTOR}){{0,1}}[ ]){{1,5}}{_FACILITY})(?![\w-])", 0.75),
    ("ORGANIZATION", rf"(?<![\w'’&.-])(?P<f>(?:{CAPS}[ ]){{1,4}}(?:ASSISTED LIVING|NURSING HOME|SENIOR LIVING|MEMORY CARE|CARE CENTER|HEALTH CENTER|MEDICAL CENTER|HOSPITAL|CLINIC|MEDICAL GROUP|INSTITUTE|PHYSICIANS|PEDIATRICS|FAMILY PRACTICE|REHAB|HIGH SCHOOL|ELEMENTARY|PHARMACY))(?![\w-])", 0.75),
    ("ORGANIZATION", rf"\b(?i:funeral home|mortuary|home health|home care|hospice|assisted living|group home|shelter|church|dialysis(?: unit| center)?|transport|ambulance|dme|preschool|day ?care)[ ]?"
                     rf"(?::[ ]*(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}})(?![\w-])|\((?P<f2>[{_UP}][^()\n]{{2,48}})\))", 0.78),
    ("ORGANIZATION", rf"(?<![\w'’&.-])(?P<v>(?:{_NAME_WORD}[ ]){{1,3}}(?:HS|H\.S\.|Elem))(?![\w-])", 0.75),
    ("ORGANIZATION", rf"\b(?i:junior|senior|sophomore|freshman|major|undergrad(?:uate)?|student|professor|teacher)[ ]at[ ](?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}})(?![\w-])", 0.76),
    ("ORGANIZATION", rf"\b(?i:preschool|day ?care|kindergarten|school|camp|classes|grade)[ ](?:at|with)[ ](?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,4}})(?![\w-])", 0.76),
    ("ORGANIZATION", rf"\A[ \t]*(?P<f>{_NAME_WORD}(?:[ ]{_NAME_WORD}){{1,4}})[ ]?\|(?=[^\n]{{0,90}}\d{{3}}[-. )]{{1,2}}\d{{3}}[-. ]\d{{4}})", 0.75),      # a fax header
    ("HOSPITAL", rf"\b(?:at|from|to)[ ](?P<v>(?:St\.?|Saint|Mount|Mt\.?)[ ]{TOK}(?:[ ]{TOK})?)(?![\w'’-])", 0.6),
    ("HOSPITAL", rf"\b(?:St\.?|Saint)[ ][{_UP}][{_LO}]{{2,14}}['’]s(?![ ](?i:wort|day|church|school|cathedral|parish|cemetery|academy|college|episcopal|lutheran|catholic)\b)(?:[- ]{TOK}){{0,1}}(?![\w'’-])", 0.72),
    ("ORGANIZATION", rf"\b(?P<f>University of {_NAME_WORD}(?:[ ]{_NAME_WORD}){{0,3}})(?![\w-])", 0.75),
    ("HOSPITAL", rf"\b(?i:at|from|to|in)[ ](?P<f>{TOK}(?:[ ]{TOK}){{1,3}})[ ](?:ED|ER|ICU|PACU|SNF|NICU|OR)\b", 0.72),
    ("ORGANIZATION", rf"(?<![\w'’&.-])(?P<f>(?:{_NAME_WORD}(?:[ ]{_CONNECTOR}){{0,1}}[ ]){{1,5}}{_CARE_HOME})(?![\w-])", 0.75),
    ("ORGANIZATION", rf"\b(?i:attends|attended|attending|enrolled (?:at|in)|student at|graduated from|goes to|school:|teaches at|member of|parishioner (?:at|of))[ ]+(?i:the[ ])?"
                     rf"(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{1,5}})(?![\w-])", 0.78),
    ("ORGANIZATION", r"\b(?i:works?|worked|working|employed|employment|employer(?: is)?|job|shift|boss|manager|supervisor|laid off|fired|retired|hired|unloading|on the job|"
                     r"absence|position|career|driver|cashier|foreman|clerk|cook|janitor|operator|mechanic|teacher|welder|volunteers?)[ ](?:(?i:as [a-z ]{3,24}|full[- ]time|part[- ]time)[ ])?(?i:at|for|by|from|with)[ ](?i:the[ ])?"
                     rf"(?P<f>{_NAME_WORD}(?:[ ](?:{_CONNECTOR}[ ])?{_NAME_WORD}){{0,5}}(?:[ ](?:Inc|LLC|Ltd|Co|Corp)\.?)?)(?![\w-])", 0.78),
    ("ORGANIZATION", rf"(?<![\w'’&.-])(?P<f>(?:{_NAME_WORD}[ ](?:(?:&|and)[ ])?){{1,4}}(?:Inc|LLC|Ltd|Corp|Co|LLP|Incorporated)\b\.?)", 0.8),
]

# -- where a run of words stops being a name --------------------------------------------------------------------------
_WORD = re.compile(r"[^\W\d_][\w'’ʻ.-]*")
_NO_NAME = GENERIC_WORDS | FUNCTION_WORDS | PERSON_VERBS | BRANDS | frozenset("""
is was are were be been has have had do does did will would can could should may might must shall not no yes none unknown self same
monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat sun
january february march april june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
colleague colleagues sir sirs madam parent parents guardian everyone all there team folks insured
male female man woman boy girl lady gentleman adult infant pleasant obese frail elderly healthy delightful unfortunate cachectic thin
caucasian white black hispanic asian african-american latina latino native american indian european african arab jewish catholic christian
muslim english spanish french mandarin cantonese vietnamese korean tagalog arabic russian portuguese creole
married single divorced widowed deceased alive living dead died disabled retired employed unemployed supportive involved aware present
autistic diabetic alcoholic epileptic schizophrenic hypertensive anemic disabled deaf blind
cancer diabetes hypertension htn cad mi stroke cva copd asthma dementia alzheimer alzheimer's parkinson parkinson's lupus gout arthritis
depression anxiety schizophrenia bipolar leukemia lymphoma melanoma obesity thyroid colon breast prostate ovarian lung
time arrival onset end beginning assistance someone nobody family mother father mom dad daughter son sister brother wife husband spouse partner
friend neighbor neighbour roommate aunt uncle niece nephew cousin grandmother grandfather caregiver relative
mr mrs ms miss dr prof baby infant newborn girlfriend boyfriend
pharmacist surgeon clinician prescriber dentist caller representative rep somebody nobody anyone insurance hospice medicare medicaid employer
somali hmong farsi punjabi hindi polish italian japanese haitian ukrainian amharic nepali burmese swahili tigrinya dari pashto urdu bengali
gujarati tamil telugu hebrew greek turkish armenian cambodian khmer lao thai tongan samoan navajo persian romanian asl
ready clean dirty empty open blocked assigned pending closed available blood urine sample samples specimen tech results
also however unfortunately fortunately sadly luckily honestly currently recently actually finally lately usually apparently meanwhile
which what when where who whom why how whose did any okay ok yes no lets let's hey um uh today tomorrow yesterday tonight
aureus epidermidis pneumoniae coli pyogenes agalactiae difficile diff pylori fib cereus faecalis faecium influenzae marcescens
ordered recommended advised prescribed told wanted stopped started increased decreased changed referred suggested mentioned
examined performed informed confirmed refused talked asked wrote sent put took appt appts noon midnight
continue continued continues start started stop stopped increase decrease hold resume recommend recommends recommended advised advises
notified called paged states stated reports reported denies denied agrees agreed aware requests requested ordered wants wanted
review reviewed discussed discuss evaluate evaluated manage managed completed pending signed read noted seen see saw reviewed cosigned
given gave give take takes taken brought helps helped lives lived works worked feels felt needs needed came comes arrived
return returns up down out off back foot hand bones joints note notes noted per via re plan assessment impression history exam labs vitals allergies meds medications hpi ros pmh
line lines manager managers coordinator navigator director station educator practitioner practitioners assistant assistants aide
charge float lead night triage discharge primary relief staff outside main side
""".split())
_ENDS_LIKE_A_VERB = re.compile(r"(?:ed|ing|tion|ment|ly|ous|ive|able|ness)$")


# Specialties and abstract nouns, by an ending no name has: "f/u with Hematology-Oncology", "session with Mindfulness".
_NOUN_END = re.compile(r"(?:olog(?:y|ist)|iatr(?:y|ics|ist)|surgery|therapy|medicine|icu|tion|(?:ful|ll|i)ness|ism|health|sure|(?:on|u|ic)ally|ately|ously)$")


def _stops(word: str) -> bool:
    low = word.lower().strip(".'’-").replace("’", "'")
    return low in _NO_NAME


def _no_name(word: str) -> bool:
    return _stops(word) or _NOUN_END.search(word.lower().strip(".'’-")) is not None


# Surnames that are small words of English too: "Dr. Do", "Le, Minh MD", "RN To".
_SURNAME_WORDS = frozenset("ward post case cook parks day page call marshall bishop dean form core".split())       # after a given name
_MONTH_NAMES = frozenset("jan jun".split())                                                                          # "Jun Siddiqui"
_SHORT_SURNAMES = frozenset("do an to so my see may will in on or no ha he you hi us le la long an".split())


def name_run(text: str, start: int, end: int, evident: bool = False, skip: bool = False) -> tuple[int, int] | None:
    """The part of [start, end) that reads as a name: up to the first word that is none. A given name that is
    a word too ("Will", "Grace") may come first, and an ordinary surname ("Black", "White") after a given name;
    after a title or before a credential (`evident`), so may a surname such as "Do". With `skip`, ordinary words
    in front are passed over ("Per Margaret Whitlock (uncle)")."""
    if skip:
        words = list(_WORD.finditer(text, start, end))
        for i, m in enumerate(words):
            if m.group().lower() in _MONTH_NAMES and re.match(rf"[ ](?:[A-Z]\.?[ ])?{TOK}", text[m.end():end]):
                start = m.start()
                break
            surname = m.group().lower() in COMMON_WORDS and i + 1 < len(words) and not _stops(words[i + 1].group())
            if surname or not _stops(m.group()) or m.group().lower().strip(".") in GIVEN_WORD_NAMES or evident and m.group().lower() in _SHORT_SURNAMES:
                start = m.start()
                break
    stop = None
    for i, m in enumerate(_WORD.finditer(text, start, end)):
        word = m.group()
        low = word.lower().strip(".'’-")
        if skip and stop is not None:
            stop = min(m.end(), end)                      # the credential or the relative follows: all of it is the name
            continue
        if i > 0 and low in _SURNAME_WORDS and word.istitle():
            stop = min(m.end(), end)
            continue
        if i == 0 and low in _MONTH_NAMES and re.match(rf"[ ](?:[A-Z]\.?[ ])?{TOK}", text[m.end():end]):
            stop = min(m.end(), end)
            continue
        if len(low) > 1 and _no_name(word) and not (i == 0 and (low in GIVEN_WORD_NAMES or evident and word.istitle() and low in _SHORT_SURNAMES)) and not (i > 0 and low in COMMON_WORDS and not _finite(low)):
            break
        stop = min(m.end(), end)
    if stop is None:
        return None
    value = text[start:stop].rstrip(" ,;-")
    if not value or len(value.strip(".")) < 2:
        return None
    return start, start + len(value)


def _finite(word: str) -> bool:
    """A word that is a verb or a small word before it is anybody's surname."""
    return word in PERSON_VERBS or word in FUNCTION_WORDS or word in ("may", "will", "care", "well", "said", "head", "back", "chief", "nurse", "patient", "doc")


_BARE = frozenset("college university church school academy parish library shelter pharmacy laboratory industries construction hospital clinic".split())


def _facility(text: str, start: int, end: int) -> tuple[int, int] | None:
    """A facility, school or employer without the ordinary words before its own name ("Visit Mercy Clinic"), or
    None when nothing but ordinary words is left ("Wound Care Clinic", "Home Health")."""
    words = list(_WORD.finditer(text, start, end))
    while words and _stops(words[0].group()) and words[0].group().lower() not in ("our", "st."):
        first = words.pop(0)
        if len(words) == 1 and words[0].group().istitle() and first.group().istitle() and first.group().lower() in GENERIC_WORDS and not _no_name(words[0].group()):
            words.insert(0, first)                        # "Home Depot", "Family Dollar"
            break
    before = text[start:words[0].start()] if words else ""
    if before.endswith("The ") and re.search(r"[a-z,][ ]$", text[max(0, start - 2):start + len(before) - 4]):
        words.insert(0, re.compile("The").match(text, words[0].start() - 4))      # "at The Birches Memory Care"
    if not words or all(_stops(w.group()) or w.group().lower() in _BARE or w.group() in ACRONYMS for w in words) or (len(words) == 1 and words[0].group().isupper() and len(words[0].group()) <= 3):
        return None
    if text[words[0].start():end].casefold() in PAYER_NAMES:
        return None                                       # "Delta Dental"
    if re.match(r"(?:College|Academy|Society|Board|Association|Department) (?:of|for)\b", text[words[0].start():end]):
        return None                                       # a learned society, not where somebody is
    if len(words) == 1 and words[0].group().lower() in ("home", "disability", "god", "covid", "covid-19"):
        return None
    return words[0].start(), end


_NOT_A_TOWN = frozenset("""assisted apartment apartments bed room floor icu ed er hospice rehab skilled nursing sitting standing supine prone chair
wheelchair chief chair professor fellow resident director manager lead supervisor faculty staff dean president attending surgery radiology medicine therapy telemetry isolation stage phase group class god spring summer fall winter
christmas easter thanksgiving baseline clinic home school work prison jail custody""".split())


def _town(text: str, start: int, end: int) -> tuple[int, int] | None:
    """A town after "lives in" or before a state: no country, state, month, ward or generic word."""
    value = text[start:end]
    low = " ".join(value.lower().split())
    words = [w.strip(".,'’") for w in low.split()]
    if low in US_STATES or low in COUNTRIES or low in COUNTRY_CODES or low.title() in ("United States", "Puerto Rico"):
        return None
    if re.fullmatch(_PROVINCES, value) or words[0] in _NOT_A_TOWN or all(w in _NO_NAME for w in words) or _no_name(words[0]):
        return None
    if CREDENTIALS_ONLY.fullmatch(value):
        return None                                       # "Aylin Yılmaz, MD, PhD"
    if words[-1] in ("hospital", "clinic", "center", "centre", "health", "university", "college", "church", "school", "airport"):
        return None                                       # a facility: other rules name it
    return start, end


# Payers that are nobody's name ("contact Aetna at"), without Oscar, Molina, Kaiser...
_PAYERS_ONLY = PAYER_NAMES - {"oscar", "molina", "kaiser", "magellan", "clover", "geisinger", "tufts", "anthem"}
_CLINICAL_WORDS = frozenset(w.lower() for t in CLINICAL_TERMS for w in t.split() if len(w) > 3)
_RULES = Rules(pattern for _, pattern, _ in CHART_PATTERNS)
_KINDS = [(kind, score, f"{_START}(?P<" in pattern) for kind, pattern, score in CHART_PATTERNS]
_MANY = re.compile(rf"\b(?i:{_KIN_MANY})[ ]*[,:(]?[ ](?i:are |named |include |is )?(?P<names>{TOK}(?:[ ]{TOK})?(?:[ ]?\(\d{{1,2}}\))?(?:(?:,[ ](?:and[ ])?|[ ](?:and|&)[ ]|,)(?:{TOK}(?:[ ]{TOK})?)(?:[ ]?\(\d{{1,2}}\))?){{0,7}})")
_ONE = re.compile(rf"{TOK}(?:[ ]{TOK})?")


def _medical(value: str) -> bool:
    """Starts with a medicine, a disease or a sign: nothing to ask about after "from" and "in"."""
    from .eponyms import EPONYMS

    first = value.split()[0].lower().strip(".,'’")
    return first in MEDICINES or first in EPONYMS or drug_like(first) or first in _CLINICAL_WORDS


def _no_person(value: str) -> bool:
    """A payer or a medicine where a name could stand: "contact Aetna at", "session w/ Skyrizi"."""
    first, last = value.split()[0].strip(","), value.rsplit(", ", 1)[-1]
    return value in _PAYERS_ONLY or first in MEDICINES or drug_like(first) or value != last and (last in US_STATES or last in COUNTRIES)


def chart_hits(text: str) -> list[tuple[int, int, str, float]]:
    """(start, end, category, score) of every rule of this module."""
    out: list[tuple[int, int, str, float]] = []
    for number, m in _RULES.matches(text):
        kind, score, skip = _KINDS[number]
        groups = m.re.groupindex
        name = next((g for g in ("t", "n", "n2", "c") if g in groups and m.group(g)), None)
        if name == "c" and not caps_line(text, m.start()):
            continue
        if "m" in groups:
            span = name_run(text, *m.span("m" if m.group("m") else "m2"), skip=skip)
            span = span if span and len(text[span[0]:span[1]].split()) > 1 else None      # "To: Quest Diagnostics"
        elif name:
            span = name_run(text, *m.span(name), evident=name == "t", skip=skip)
            if span and text[span[0]].islower() and _ENDS_LIKE_A_VERB.search(text[span[0]:span[1]]):
                out.append((*span, kind, 0.2))        # "dr ordered mri": asked, not replaced
                continue
        elif "f" in groups:
            span = _facility(text, *m.span("f" if m.group("f") else "f2"))
        elif "a" in groups:                           # "transported to MGH", never "to PACU"
            known = m.group("a") in ACRONYMS or _stops(m.group("a")) or m.group()[:4].isupper()
            span = None if known else m.span("a")
        elif "p" in groups:
            span = _town(text, *m.span("p"))
            if span and score < 0.3 and _medical(text[slice(*span)]):
                continue                              # "from Humira", "in Crohn"
        elif kind == "CITY":
            span = _town(text, *m.span("v"))
        else:
            span = m.span("v") if "v" in groups else m.span()
        if span and score < 0.3 and kind == "PATIENT" and (_medical(text[slice(*span)]) or _no_name(text[slice(*span)].split()[0])):
            continue
        if span and span[1] > span[0] and not ((name or "m" in groups) and _no_person(text[slice(*span)].casefold())):
            out.append((*span, kind, score))
    for m in _MANY.finditer(text):
        for one in _ONE.finditer(text, *m.span("names")):
            span = name_run(text, *one.span())
            if span:
                out.append((*span, "PERSON", 0.85))
    return out
