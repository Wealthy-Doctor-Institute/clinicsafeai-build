"""What an attribute of a download may hold (R5.2, SEC-11, CLAUDE.md invariant 9).

The Word and workbook writers rebuild the source's layout through allow-lists of elements. An attribute's
value is a free string in the XML of any file, though: `<w:jc w:val="Maria Gonzalez 4482913"/>` is an allowed
element, and neither the engine, the reviewer nor the download re-scan ever sees that value. These two tables
say what each attribute can mean to Word and Excel (ISO/IEC 29500-1 and -4): one word of a closed set, a
measure, a colour, yes or no, a language, a cell. `kept` writes a value only when it fits; an attribute that is
not in the table is left out, so an element added to an allow-list carries nothing until its attributes are
added here too.

What cannot be told apart is a number of up to five digits (or the decimals of one) from a measure, and six or
eight digits from a colour. Numbers that only name something (a list, a note, a number format) say nothing about
the look, so the writers count those anew and never carry the source's.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from ._names import builtin_style_name, known_font

Fits = Callable[[str], bool]
Table = dict[str, dict[str, Fits]]


def _words(text: str) -> Fits:
    return frozenset(text.split()).__contains__


def _like(pattern: str, flags: int = 0) -> Fits:
    compiled = re.compile(pattern, flags)
    return lambda value: compiled.fullmatch(value) is not None


def _whole(low: int, high: int) -> Fits:
    """A whole number from `low` to `high`, written in ASCII digits."""
    digits = re.compile(r"-?[0-9]{1,7}")
    return lambda value: digits.fullmatch(value) is not None and low <= int(value) <= high


def kept(table: Table, element: str, attributes: Iterable[tuple[str, str]]) -> list[tuple[str, str]] | None:
    """The attributes of an element that a download may carry.

    Args:
        table: `WORD` or `EXCEL`.
        element: The element's name, without its namespace.
        attributes: (name, value) of each attribute the source gave it.

    Returns:
        The attributes whose value fits, in order. None when the element says nothing, or something else,
        without one that was left out (`<w:b w:val="?"/>` without its value would mean bold): the writer then
        leaves the element out.
    """
    fits = table.get(element, {})
    out = []
    for name, value in attributes:
        if name not in fits:
            continue
        if fits[name](value):
            out.append((name, value))
        elif name == "val" or name in _NEEDED.get(element, ()):
            return None
    return out


# Attributes an element is nothing without, besides "val".
_NEEDED = {
    "tab": ("pos",), "tblStylePr": ("type",), "pgSz": ("w", "h"),
    "pgMar": ("top", "right", "bottom", "left", "header", "footer", "gutter"),
    **dict.fromkeys(("tblW", "tcW", "tblInd", "tblCellSpacing", "wBefore", "wAfter"), ("w", "type")),
    "compatSetting": ("name", "uri"),
    "col": ("min", "max"), "stop": ("position",), "sheetView": ("workbookViewId",), "sheetFormatPr": ("defaultRowHeight",),
    "pane": ("xSplit", "ySplit", "topLeftCell", "activePane", "state"), "selection": ("pane", "activeCell", "activeCellId", "sqref"),
    "pageMargins": ("left", "right", "top", "bottom", "header", "footer"),
}

# -- Word ----------------------------------------------------------------------------------------------
_YES_NO = _words("0 1 true false on off")
_COUNT = _like(r"-?[0-9]{1,5}")
# Twentieths of a point and the like, with a unit or as a share. Google Docs writes "359.9999999999999".
_MEASURE = _like(r"-?[0-9]{1,5}(?:\.[0-9]{1,20})?(?:mm|cm|in|pt|pc|pi|%)?")
_COLOR = _like(r"auto|#?[0-9A-Fa-f]{6}")
_SHADE = _like(r"[0-9A-Fa-f]{1,2}")
_THEME_COLOR = _words("dark1 light1 dark2 light2 accent1 accent2 accent3 accent4 accent5 accent6 hyperlink followedHyperlink "
                      "none background1 text1 background2 text2")
_THEME_FONT = _words("majorEastAsia majorBidi majorAscii majorHAnsi minorEastAsia minorBidi minorAscii minorHAnsi")
# A language: two letters or one of the three-letter ones Windows knows, then a script and a country.
_LANGUAGE = _like(r"x-none|(?:[a-z]{2}|arn|bin|chr|dsb|fil|fuv|gsw|haw|hsb|ibb|kok|mni|moh|nqo|nso|pap|prs|quc|qut|quz|sah|sma|"
                  r"smj|smn|sms|syr|tzm|wen)(?:-(?:arab|beng|cans|cher|cyrl|deva|guru|hans|hant|latn|mong|tfng|yiii))?"
                  r"(?:-(?:[a-z]{2}|[0-9]{3}))?(?:_tradnl|-valencia)?", re.IGNORECASE)
_NUMBER_FORMAT = _words("""decimal upperRoman lowerRoman upperLetter lowerLetter ordinal cardinalText ordinalText hex chicago
ideographDigital japaneseCounting aiueo iroha decimalFullWidth decimalHalfWidth japaneseLegal japaneseDigitalTenThousand
decimalEnclosedCircle decimalFullWidth2 aiueoFullWidth irohaFullWidth decimalZero bullet ganada chosung decimalEnclosedFullstop
decimalEnclosedParen decimalEnclosedCircleChinese ideographEnclosedCircle ideographTraditional ideographZodiac
ideographZodiacTraditional taiwaneseCounting ideographLegalTraditional taiwaneseCountingThousand taiwaneseDigital chineseCounting
chineseLegalSimplified chineseCountingThousand koreanDigital koreanCounting koreanLegal koreanDigital2 vietnameseCounting
russianLower russianUpper none numberInDash hebrew1 hebrew2 arabicAlpha arabicAbjad hindiVowels hindiConsonants hindiNumbers
hindiCounting thaiLetters thaiNumbers thaiCounting bahtText dollarText custom""")
_LINE = _words("""nil none single thick double dotted dashed dotDash dotDotDash triple thinThickSmallGap thickThinSmallGap
thinThickThinSmallGap thinThickMediumGap thickThinMediumGap thinThickThinMediumGap thinThickLargeGap thickThinLargeGap
thinThickThinLargeGap wave doubleWave dashSmallGap dashDotStroked threeDEmboss threeDEngrave outset inset
apples archedScallops babyPacifier babyRattle balloons3Colors balloonsHotAir basicBlackDashes basicBlackDots basicBlackSquares
basicThinLines basicWhiteDashes basicWhiteDots basicWhiteSquares basicWideInline basicWideMidline basicWideOutline bats birds
birdsFlight cabins cakeSlice candyCorn celticKnotwork certificateBanner chainLink champagneBottle checkedBarBlack checkedBarColor
checkered christmasTree circlesLines circlesRectangles classicalWave clocks compass confetti confettiGrays confettiOutline
confettiStreamers confettiWhite cornerTriangles couponCutoutDashes couponCutoutDots crazyMaze creaturesButterfly creaturesFish
creaturesInsects creaturesLadyBug crossStitch cup decoArch decoArchColor decoBlocks diamondsGray doubleD doubleDiamonds earth1
earth2 earth3 eclipsingSquares1 eclipsingSquares2 eggsBlack fans film firecrackers flowersBlockPrint flowersDaisies flowersModern1
flowersModern2 flowersPansy flowersRedRose flowersRoses flowersTeacup flowersTiny gems gingerbreadMan gradient handmade1 handmade2
heartBalloon heartGray hearts heebieJeebies holly houseFunky hypnotic iceCreamCones lightBulb lightning1 lightning2 mapPins
mapleLeaf mapleMuffins marquee marqueeToothed moons mosaic musicNotes northwest ovals packages palmsBlack palmsColor paperClips
papyrus partyFavor partyGlass pencils people peopleWaving peopleHats poinsettias postageStamp pumpkin1 pushPinNote2 pushPinNote1
pyramids pyramidsAbove quadrants rings safari sawtooth sawtoothGray scaredCat seattle shadowedSquares sharksTeeth shorebirdTracks
skyrocket snowflakeFancy snowflakes sombrero southwest stars starsTop stars3d starsBlack starsShadowed sun swirligig tornPaper
tornPaperBlack trees triangleParty triangles triangle1 triangle2 triangleCircle1 triangleCircle2 shapes1 shapes2 tribal1 tribal2
tribal3 tribal4 tribal5 tribal6 twistedLines1 twistedLines2 vine waveline weavingAngles weavingBraid weavingRibbon weavingStrips
whiteFlowers woodwork xIllusions zanyTriangles zigZag zigZagStitch custom""")
_PATTERN = _words("""nil clear solid horzStripe vertStripe reverseDiagStripe diagStripe horzCross diagCross thinHorzStripe
thinVertStripe thinReverseDiagStripe thinDiagStripe thinHorzCross thinDiagCross pct5 pct10 pct12 pct15 pct20 pct25 pct30 pct35
pct37 pct40 pct45 pct50 pct55 pct60 pct62 pct65 pct70 pct75 pct80 pct85 pct87 pct90 pct95""")
_ALIGNMENT = _words("start center end both mediumKashida distribute numTab highKashida lowKashida thaiDistribute left right")
_VERTICAL = _words("top center both bottom")


def _own_style(value: str) -> bool:
    """A style as a Word download names it: Word's own, or the neutral id the writer gave it."""
    return builtin_style_name(value) or re.fullmatch(r"CustomStyle[0-9]{1,5}", value) is not None


_TINTS = {"themeColor": _THEME_COLOR, "themeTint": _SHADE, "themeShade": _SHADE}
_EDGE = {"val": _LINE, "color": _COLOR, "sz": _MEASURE, "space": _MEASURE, "shadow": _YES_NO, "frame": _YES_NO, **_TINTS}
_WIDTH = {"w": _MEASURE, "type": _words("nil pct dxa auto")}
_CORNERS = "firstRow lastRow firstColumn lastColumn"

WORD: Table = {
    **{name: {"val": _YES_NO} for name in """
        b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid rtl cs keepNext keepLines
        pageBreakBefore widowControl suppressLineNumbers suppressAutoHyphens contextualSpacing mirrorIndents bidi adjustRightInd
        kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN noEndnote titlePg rtlGutter bidiVisual cantSplit
        tblHeader noWrap tcFitText hideMark autoRedefine hidden semiHidden unhideWhenUsed qFormat locked isLgl
        evenAndOddHeaders""".split()},
    **{name: {"val": _MEASURE} for name in "w kern position sz szCs defaultTabStop".split()},
    **{name: {"val": _COUNT} for name in """numStart gridBefore gridAfter gridSpan uiPriority lvlRestart startOverride
        tblStyleRowBandSize tblStyleColBandSize numId abstractNumId""".split()},
    **{name: {"val": _own_style} for name in "pStyle rStyle tblStyle basedOn next link styleLink numStyleLink".split()},
    **{name: _WIDTH for name in "tblW tcW tblInd tblCellSpacing wBefore wAfter".split()},
    **{name: _EDGE for name in "insideH insideV tl2br tr2bl between bar bdr".split()},
    **{name: _EDGE | _WIDTH for name in "top left bottom right end".split()},          # a border or a cell margin
    "start": _EDGE | _WIDTH | {"val": lambda value: _LINE(value) or _COUNT(value)},     # or a list's first number
    "ilvl": {"val": _whole(0, 8)}, "outlineLvl": {"val": _whole(0, 9)},
    "lvl": {"ilvl": _whole(0, 8)}, "lvlOverride": {"ilvl": _whole(0, 8)},
    # characters
    "rFonts": {**dict.fromkeys(("ascii", "hAnsi", "eastAsia", "cs"), known_font), "hint": _words("default eastAsia cs"),
               "cstheme": _THEME_FONT},
    "color": {"val": _COLOR, **_TINTS},
    "highlight": {"val": _words("black blue cyan green magenta red yellow white darkBlue darkCyan darkGreen darkMagenta darkRed "
                                "darkYellow darkGray lightGray none")},
    "u": {"val": _words("single words double thick dotted dottedHeavy dash dashedHeavy dashLong dashLongHeavy dotDash "
                        "dashDotHeavy dotDotDash dashDotDotHeavy wave wavyHeavy wavyDouble none"), "color": _COLOR, **_TINTS},
    "effect": {"val": _words("blinkBackground lights antsBlack antsRed shimmer sparkle none")},
    "vertAlign": {"val": _words("baseline superscript subscript")},
    "em": {"val": _words("none dot comma circle underDot")},
    "lang": dict.fromkeys(("val", "eastAsia", "bidi"), _LANGUAGE),
    "shd": {"val": _PATTERN, "color": _COLOR, "fill": _COLOR, "themeFill": _THEME_COLOR, "themeFillTint": _SHADE,
            "themeFillShade": _SHADE, **_TINTS},
    # paragraphs
    "spacing": {**dict.fromkeys(("val", "before", "after", "line"), _MEASURE), "lineRule": _words("auto exact atLeast"),
                **dict.fromkeys(("beforeLines", "afterLines"), _COUNT),
                **dict.fromkeys(("beforeAutospacing", "afterAutospacing"), _YES_NO)},
    "ind": {**dict.fromkeys("start end left right hanging firstLine".split(), _MEASURE),
            **dict.fromkeys("startChars endChars leftChars rightChars hangingChars firstLineChars".split(), _COUNT)},
    "jc": {"val": _ALIGNMENT}, "lvlJc": {"val": _ALIGNMENT},
    "textDirection": {"val": _words("tb rl lr tbV rlV lrV btLr lrTb lrTbV tbLrV tbRl tbRlV")},
    "textAlignment": {"val": _words("top center baseline bottom auto")},
    "tab": {"val": _words("clear start center end decimal bar num left right"), "pos": _MEASURE,
            "leader": _words("none dot hyphen underscore heavy middleDot")},
    # sections
    "type": {"val": _words("nextPage nextColumn continuous evenPage oddPage")},
    "pgSz": {"w": _MEASURE, "h": _MEASURE, "orient": _words("portrait landscape"), "code": _COUNT},
    "pgMar": dict.fromkeys(_NEEDED["pgMar"], _MEASURE),
    "pgBorders": {"zOrder": _words("front back"), "display": _words("allPages firstPage notFirstPage"),
                  "offsetFrom": _words("page text")},
    "lnNumType": {"countBy": _COUNT, "start": _COUNT, "distance": _MEASURE, "restart": _words("newPage newSection continuous")},
    "pgNumType": {"fmt": _NUMBER_FORMAT, "start": _COUNT, "chapStyle": _COUNT,
                  "chapSep": _words("hyphen period colon emDash enDash")},
    "cols": {"equalWidth": _YES_NO, "space": _MEASURE, "num": _COUNT, "sep": _YES_NO},
    "col": {"w": _MEASURE, "space": _MEASURE},
    "docGrid": {"type": _words("default lines linesAndChars snapToChars"), "linePitch": _COUNT, "charSpace": _COUNT},
    "vAlign": {"val": _VERTICAL},
    "pos": {"val": _words("pageBottom beneathText sectEnd docEnd")},
    "numFmt": {"val": _NUMBER_FORMAT},                       # "format", a custom list number, is free text
    "numRestart": {"val": _words("continuous eachSect eachPage")},
    # tables
    "gridCol": {"w": _MEASURE},
    "tblpPr": {**dict.fromkeys("leftFromText rightFromText topFromText bottomFromText tblpX tblpY".split(), _MEASURE),
               **dict.fromkeys(("vertAnchor", "horzAnchor"), _words("text margin page")),
               "tblpXSpec": _words("left center right inside outside"),
               "tblpYSpec": _words("inline top center bottom inside outside")},
    "tblOverlap": {"val": _words("never overlap")},
    "tblLayout": {"type": _words("fixed autofit")},
    "tblLook": {"val": _like(r"[0-9A-Fa-f]{1,4}"), **dict.fromkeys(f"{_CORNERS} noHBand noVBand".split(), _YES_NO)},
    "cnfStyle": {"val": _like(r"[01]{12}"), **dict.fromkeys(
        f"{_CORNERS} oddVBand evenVBand oddHBand evenHBand firstRowFirstColumn firstRowLastColumn lastRowFirstColumn "
        "lastRowLastColumn".split(), _YES_NO)},
    "trHeight": {"val": _MEASURE, "hRule": _words("auto exact atLeast")},
    "hMerge": {"val": _words("continue restart")}, "vMerge": {"val": _words("continue restart")},
    # styles, lists and settings
    "style": {"type": _words("paragraph character table numbering"), "default": _YES_NO, "customStyle": _YES_NO,
              "styleId": _own_style},
    "tblStylePr": {"type": _words("wholeTable firstRow lastRow firstCol lastCol band1Vert band2Vert band1Horz band2Horz neCell "
                                  "nwCell seCell swCell")},
    "suff": {"val": _words("tab space nothing")},
    "multiLevelType": {"val": _words("singleLevel multilevel hybridMultilevel")},
    "compatSetting": {"name": _words("compatibilityMode overrideTableStyleFontSizeAndJustification enableOpenTypeFeatures "
                                     "doNotFlipMirrorIndents differentiateMultirowTableHeaders "
                                     "useWord2013TrackBottomHyphenation allowHyphenationAtTrackBottom "
                                     "allowTextAfterFloatingTableBreak"),
                      "uri": _words("http://schemas.microsoft.com/office/word"), "val": _like(r"[01]|1[0-9]|true|false")},
}

# -- Excel ---------------------------------------------------------------------------------------------
LAST_ROW, LAST_COLUMN = 1_048_576, 16_384                       # the last cell of a sheet is XFD1048576
_TRUE_FALSE = _words("0 1 true false")
_NUMBER = _like(r"-?(?:[0-9]{1,5}(?:\.[0-9]{0,20})?|\.[0-9]{1,20})(?:[eE][-+]?[0-9]{1,3})?")
_INDEX = _whole(0, 65_535)                                       # the most formats a workbook can have
_OUTLINE = _whole(0, 7)
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


def cell_place(ref: str) -> tuple[int, int] | None:
    """(row, column) of a cell such as "B12", from 1; None when no sheet has it."""
    match = _CELL.fullmatch(ref)
    if match is None:
        return None
    column = 0
    for letter in match.group(1):
        column = column * 26 + ord(letter) - 64
    row = int(match.group(2))
    return (row, column) if row <= LAST_ROW and column <= LAST_COLUMN else None


def cell_range(ref: str) -> bool:
    """Whether `ref` is a cell or a range of cells of a sheet ("A1:D30")."""
    corners = ref.split(":")
    return len(corners) <= 2 and all(cell_place(corner) for corner in corners)


def _one_cell(value: str) -> bool:
    return cell_place(value) is not None


def _cell_ranges(value: str) -> bool:
    return all(cell_range(ref) for ref in value.split(" "))


# Money as a number format names it ("[$USD]", "[$kr-41D]"): any other word there is free text.
_MONEY = "|".join(re.escape(word) for word in """
EUR USD GBP CHF CAD AUD NZD JPY CNY RMB HKD TWD KRW INR SEK NOK DKK ISK PLN CZK HUF RON BGN HRK RSD TRY RUB UAH ILS SAR AED EGP
ZAR NGN KES MXN BRL ARS CLP COP PEN SGD THB MYR IDR PHP VND PKR BDT kr kr. Kč zł Ft lei лв лв. р. руб. din. DM F Fr. SFr. Rs Rs.
R R$ RM Rp TL S/ S/. A$ C$ US$ NT$ HK$ NZ$ S$ Lt Ls""".split())
# The country of a date or an amount: its number, after the kind of digits and the calendar where they are not the usual ones.
_COUNTRY = r"(?:[0-9A-Fa-f]{0,2}[01][0-9A-Fa-f])?[0-9A-Fa-f]{1,4}"
# The pieces of a number format that show no words of the file: places for digits, dates and times, colours, conditions with a
# round number, money, signs. A digit stands for itself only under a fraction ("# ?/8").
_FORMAT_PIECE = re.compile(rf"""
    General | AM/PM | A/P | [eE][-+](?=[0\#?]) | [bB][12] | [年月日]
  | (?<![A-Za-z]) (?: [ymdhs]{{1,14}} | [YMDHS]{{1,14}} | [aA]{{3,4}} | [bB]{{4}} | [gG]{{1,3}}[eE]{{0,2}} | [eE]{{1,2}} ) (?![A-Za-z])
  | (?<![A-Za-z]) (?: [ymdhs]{{1,14}} | [YMDHS]{{1,14}} ) (?=AM/PM|A/P)
  | \[ (?: (?i:black|blue|cyan|green|magenta|red|white|yellow|color\ ?[0-9]{{1,2}}) | [hH]{{1,4}} | [mM]{{1,4}} | [sS]{{1,4}} | DBNum[1-4]
        | (?:[<>]=?|=|<>) -? (?:9{{1,15}}|[1-9]0{{0,14}}|[0-9]{{1,3}}) (?:\.[0-9]{{1,2}})?
        | \$ (?:{_MONEY}|[^\w\s\]-]{{0,3}}) (?:-{_COUNTRY}|-x-sys(?:date|time)|-[a-z]{{2}}(?:-[A-Z]{{2}})?)? ) \]
  | / \ ? [1-9][0-9]{{0,2}} (?![0-9])
  | " (?P<words>[^"]*) " | \\ (?P<sign>.) | [_*] (?P<space>.)
  | [0\#?@.,;%] | [^\w"\\\[\]*]
""", re.VERBOSE)
_LETTER = re.compile(r"[^\W\d_]")


def number_format(code: str) -> bool:
    """Whether a number format shows no word, no name and no number of its own ("Patient "@, 0"4482913"): one
    that does is written as General."""
    at, digits, spaced = 0, "", 0
    while at < len(code) <= 120:
        piece = _FORMAT_PIECE.match(code, at)
        if piece is None:
            return False
        shown = (piece["words"] or "") + (piece["sign"] or "")
        digits += re.sub(r"[\D0]", "", shown + (piece["space"] or ""))
        # The room a letter takes ("_D_M", beside amounts in marks) may be left, a word spelt so may not.
        spaced = spaced + 1 if piece["space"] and _LETTER.match(piece["space"]) else 0
        if _LETTER.search(shown) or len(digits) > 2 or spaced > 2:
            return False
        at = piece.end()
    return at == len(code)


_RGB = _like(r"(?:[0-9A-Fa-f]{2})?[0-9A-Fa-f]{6}")
_EXCEL_COLOR = {"rgb": _RGB, "theme": _whole(0, 99), "tint": _NUMBER, "indexed": _whole(0, 255), "auto": _TRUE_FALSE}
_EXCEL_EDGE = {"style": _words("none thin medium dashed dotted thick double hair mediumDashed dashDot mediumDashDot dashDotDot "
                               "mediumDashDotDot slantDashDot")}
_PANE = _words("bottomRight topRight bottomLeft topLeft")

EXCEL: Table = {
    **{name: {"val": _TRUE_FALSE} for name in "b i strike condense extend outline shadow".split()},
    **{name: _EXCEL_COLOR for name in "color fgColor bgColor tabColor".split()},
    **{name: _EXCEL_EDGE for name in "left right top bottom diagonal start end vertical horizontal".split()},
    # fonts, fills, borders and cell formats
    "u": {"val": _words("single double singleAccounting doubleAccounting none")},
    "sz": {"val": _NUMBER}, "name": {"val": known_font}, "family": {"val": _whole(0, 14)}, "charset": {"val": _whole(0, 255)},
    "vertAlign": {"val": _words("baseline superscript subscript")},
    "patternFill": {"patternType": _words("none solid mediumGray darkGray lightGray darkHorizontal darkVertical darkDown darkUp "
                                          "darkGrid darkTrellis lightHorizontal lightVertical lightDown lightUp lightGrid "
                                          "lightTrellis gray125 gray0625")},
    "gradientFill": {"type": _words("linear path"), **dict.fromkeys("degree left right top bottom".split(), _NUMBER)},
    "stop": {"position": _NUMBER},
    "border": dict.fromkeys(("diagonalUp", "diagonalDown", "outline"), _TRUE_FALSE),
    "numFmt": {"numFmtId": _INDEX, "formatCode": number_format},
    "xf": {**dict.fromkeys("numFmtId fontId fillId borderId xfId".split(), _INDEX),
           **dict.fromkeys("quotePrefix pivotButton applyNumberFormat applyFont applyFill applyBorder applyAlignment "
                           "applyProtection".split(), _TRUE_FALSE)},
    "alignment": {"horizontal": _words("general left center right fill justify centerContinuous distributed"),
                  "vertical": _words("top center bottom justify distributed"), "textRotation": _whole(0, 255),
                  "indent": _whole(0, 255), "relativeIndent": _whole(-255, 255), "readingOrder": _whole(0, 2),
                  **dict.fromkeys(("wrapText", "justifyLastLine", "shrinkToFit"), _TRUE_FALSE)},
    "protection": dict.fromkeys(("locked", "hidden"), _TRUE_FALSE),
    "cellStyle": {"xfId": _INDEX, "builtinId": _whole(0, 255)},
    # sheets
    "workbookView": {"activeTab": _INDEX, "firstSheet": _INDEX, "tabRatio": _whole(0, 1000)},
    "outlinePr": dict.fromkeys("applyStyles summaryBelow summaryRight showOutlineSymbols".split(), _TRUE_FALSE),
    "pageSetUpPr": dict.fromkeys(("autoPageBreaks", "fitToPage"), _TRUE_FALSE),
    "sheetView": {**dict.fromkeys("windowProtection showFormulas showGridLines showRowColHeaders showZeros rightToLeft tabSelected "
                                  "showRuler showOutlineSymbols defaultGridColor showWhiteSpace".split(), _TRUE_FALSE),
                  "view": _words("normal pageBreakPreview pageLayout"), "topLeftCell": _one_cell, "colorId": _whole(0, 64),
                  **dict.fromkeys("zoomScale zoomScaleNormal zoomScaleSheetLayoutView zoomScalePageLayoutView".split(),
                                  _whole(0, 400)),
                  "workbookViewId": _words("0")},                # the download has one window
    "pane": {"xSplit": _NUMBER, "ySplit": _NUMBER, "topLeftCell": _one_cell, "activePane": _PANE,
             "state": _words("split frozen frozenSplit")},
    "selection": {"pane": _PANE, "activeCell": _one_cell, "activeCellId": _INDEX, "sqref": _cell_ranges},
    "sheetFormatPr": {"baseColWidth": _whole(0, 255), "defaultColWidth": _NUMBER, "defaultRowHeight": _NUMBER,
                      **dict.fromkeys("customHeight zeroHeight thickTop thickBottom".split(), _TRUE_FALSE),
                      "outlineLevelRow": _OUTLINE, "outlineLevelCol": _OUTLINE},
    "col": {"min": _whole(1, LAST_COLUMN), "max": _whole(1, LAST_COLUMN), "width": _NUMBER, "style": _INDEX, "outlineLevel": _OUTLINE,
            **dict.fromkeys("hidden bestFit customWidth phonetic collapsed".split(), _TRUE_FALSE)},
    "row": {"ht": _NUMBER, "s": _INDEX, "outlineLevel": _OUTLINE,
            **dict.fromkeys(("customHeight", "customFormat", "collapsed"), _TRUE_FALSE)},
    "c": {"s": _INDEX},
    "pageMargins": dict.fromkeys(_NEEDED["pageMargins"], _NUMBER),
    "pageSetup": {"orientation": _words("default portrait landscape"), "paperSize": _COUNT, "scale": _whole(0, 400),
                  "fitToWidth": _COUNT, "fitToHeight": _COUNT},
}
