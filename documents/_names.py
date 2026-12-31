"""Names a download may keep from its source (R5.2, SEC-11, CLAUDE.md invariant 9).

A layout carried through an allow-list still holds a few names that are free text: style names and
style ids in Word, cell style names in Excel, and font names in both. The download re-scan never reads
them, so a style named for a patient or a made-up font name would reach the download unchecked. These
lists say which names are the programs' own: a name of words from Word's built-in style names, and a
known font family. Every other name is replaced by a neutral one (the formatting itself is kept), and an
unknown font is left out, so the text falls back to the document's default font.
"""

from __future__ import annotations

import re

# Fields of docProps/app.xml that are counts, flags or the name of the program: no text of the document.
APP_NO_TEXT = frozenset("""Pages Words Characters CharactersWithSpaces Lines Paragraphs TotalTime DocSecurity ScaleCrop LinksUpToDate
SharedDoc HyperlinksChanged AppVersion Application Slides Notes HiddenSlides MMClips""".split())

# Every word of Word's built-in style names ("heading 1", "List Paragraph", "Grid Table 4 Accent 1",
# "Heading 1 Char", "Normal (Web)", "HTML Preformatted", "TOC Heading", "Balloon Text"...).
STYLE_WORDS = frozenset("""
normal indent heading index toc footnote text annotation header footer caption table of figures envelope address
return reference line number page endnote authorities macro toa list bullet title closing signature default
paragraph font body continue message subtitle salutation date first note block hyperlink followedhyperlink
followed strong emphasis document map plain e mail email html top bottom form web acronym cite code definition
keyboard preformatted sample typewriter variable subject no outline simple classic colorful columns grid effects
contemporary elegant professional subtle theme balloon placeholder spacing light shading medium dark accent
revision quote intense book bibliography char comment mention smart hashtag unresolved link lined tbl d
""".split())

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|[^A-Za-z]|$)|[A-Z]?[a-z]+|\d+")


def builtin_style_name(name: str | None) -> bool:
    """A style name or id made only of words of Word's built-in style names, or an id as Word writes it
    in Chinese, Japanese or Korean ("a", "a0", "1", "10")."""
    if not name or len(name) > 60:
        return False
    if re.fullmatch(r"[a-z]?\d{0,3}", name):
        return True
    words = _WORD.findall(name)
    rest = _WORD.sub("", name)
    if not words or re.search(r"[^ ()\-.,_]", rest):
        return False
    numbers = [w for w in words if w.isdigit()]                # "Grid Table 4 Accent 1" has two; more are a number in pieces
    return (len(numbers) <= 2 and len(numbers) < len(words)
            and all(len(w) <= 2 if w.isdigit() else w.lower() in STYLE_WORDS for w in words))


# Font families of Windows, macOS, Office and the common free families. Lower case.
FONT_FAMILIES = frozenset(f.lower() for f in """
Arial|Arial Black|Arial Narrow|Arial Rounded MT Bold|Arial Unicode MS|Aptos|Aptos Display|Aptos Narrow|Aptos Serif|
Aptos Mono|Bahnschrift|Book Antiqua|Bookman Old Style|Calibri|Calibri Light|Cambria|Cambria Math|Candara|Century|
Century Gothic|Century Schoolbook|Comic Sans MS|Consolas|Constantia|Corbel|Courier|Courier New|Ebrima|Franklin Gothic Book|
Franklin Gothic Medium|Franklin Gothic Demi|Gabriola|Gadugi|Garamond|Georgia|Gill Sans MT|Gill Sans|Haettenschweiler|
Impact|Ink Free|Javanese Text|Leelawadee|Leelawadee UI|Lucida Bright|Lucida Console|Lucida Sans|Lucida Sans Unicode|
Lucida Fax|Lucida Calligraphy|Lucida Handwriting|Malgun Gothic|Marlett|Microsoft Himalaya|Microsoft JhengHei|
Microsoft New Tai Lue|Microsoft PhagsPa|Microsoft Sans Serif|Microsoft Tai Le|Microsoft YaHei|Microsoft Yi Baiti|
MingLiU|MingLiU-ExtB|PMingLiU|Mongolian Baiti|MS Gothic|MS PGothic|MS UI Gothic|MS Mincho|MS PMincho|MV Boli|
Myanmar Text|Nirmala UI|Palatino Linotype|Palatino|Segoe Print|Segoe Script|Segoe UI|Segoe UI Black|Segoe UI Emoji|
Segoe UI Historic|Segoe UI Light|Segoe UI Semibold|Segoe UI Semilight|Segoe UI Symbol|SimSun|SimSun-ExtB|NSimSun|
SimHei|KaiTi|FangSong|DengXian|DengXian Light|Sitka|Sitka Text|Sitka Heading|Sylfaen|Symbol|Tahoma|Times|
Times New Roman|Trebuchet MS|Verdana|Webdings|Wingdings|Wingdings 2|Wingdings 3|Yu Gothic|Yu Gothic UI|Yu Mincho|
Meiryo|Meiryo UI|Batang|BatangChe|Gulim|GulimChe|Dotum|DotumChe|Gungsuh|Mangal|Kalinga|Kartika|Latha|Raavi|Shruti|
Tunga|Vrinda|Gautami|Iskoola Pota|Kokila|Utsaah|Aparajita|Vani|Euphemia|Plantagenet Cherokee|Estrangelo Edessa|
Traditional Arabic|Simplified Arabic|Arabic Typesetting|Sakkal Majalla|Andalus|Aldhabi|Urdu Typesetting|David|
Miriam|Miriam Fixed|Narkisim|Aharoni|Rod|FrankRuehl|Levenim MT|Gisha|Angsana New|AngsanaUPC|Cordia New|
CordiaUPC|Browallia New|BrowalliaUPC|DilleniaUPC|EucrosiaUPC|FreesiaUPC|IrisUPC|JasmineUPC|KodchiangUPC|LilyUPC|
DaunPenh|DokChampa|Khmer UI|Lao UI|Shonar Bangla|Vijaya|Tw Cen MT|Rockwell|Perpetua|Bodoni MT|Baskerville Old Face|
Bell MT|Berlin Sans FB|Bernard MT Condensed|Bookshelf Symbol 7|Britannic Bold|Brush Script MT|Californian FB|Castellar|
Centaur|Colonna MT|Cooper Black|Copperplate Gothic Bold|Copperplate Gothic Light|Curlz MT|Edwardian Script ITC|
Elephant|Engravers MT|Eras Medium ITC|Felix Titling|Footlight MT Light|Forte|Freestyle Script|French Script MT|
Gigi|Goudy Old Style|Harrington|High Tower Text|Imprint MT Shadow|Informal Roman|Jokerman|Juice ITC|Kristen ITC|
Kunstler Script|Maiandra GD|Matura MT Script Capitals|Mistral|Modern No. 20|Monotype Corsiva|Niagara Engraved|
Old English Text MT|Onyx|Papyrus|Parchment|Playbill|Poor Richard|Pristina|Rage Italic|Ravie|Script MT Bold|
Showcard Gothic|Snap ITC|Stencil|Tempus Sans ITC|Viner Hand ITC|Vivaldi|Vladimir Script|Wide Latin|Agency FB|
Algerian|Blackadder ITC|Bradley Hand ITC|Chiller|Gloucester MT Extra Condensed|Gill Sans Ultra Bold|Gill Sans MT Condensed|
Helvetica|Helvetica Neue|Avenir|Avenir Next|Avenir Next Condensed|Futura|Optima|Menlo|Monaco|Geneva|Lucida Grande|
Baskerville|Didot|Hoefler Text|American Typewriter|Andale Mono|Apple Chancery|Apple SD Gothic Neo|Big Caslon|Chalkboard|
Chalkboard SE|Charter|Cochin|Copperplate|Gill Sans|Herculanum|Hiragino Sans|Hiragino Mincho ProN|Hiragino Kaku Gothic ProN|
Iowan Old Style|Marker Felt|Noteworthy|Palatino|Papyrus|PingFang SC|PingFang TC|PingFang HK|Rockwell|San Francisco|
SF Pro|SF Pro Text|SF Pro Display|SF Mono|Skia|Snell Roundhand|STHeiti|STSong|STKaiti|Songti SC|Heiti SC|Kaiti SC|
Superclarendon|Trattatello|Zapfino|Athelas|Seravek|Charter|Lato|Open Sans|Roboto|Roboto Condensed|Roboto Mono|
Roboto Slab|Source Sans Pro|Source Sans 3|Source Serif Pro|Source Serif 4|Source Code Pro|Noto Sans|Noto Serif|
Noto Sans CJK SC|Noto Sans Mono|Liberation Sans|Liberation Serif|Liberation Mono|DejaVu Sans|DejaVu Serif|DejaVu Sans Mono|
Public Sans|Inter|Montserrat|Raleway|Poppins|Ubuntu|Ubuntu Mono|Merriweather|Playfair Display|PT Sans|PT Serif|
Nunito|Nunito Sans|Oswald|Work Sans|IBM Plex Sans|IBM Plex Serif|IBM Plex Mono|Fira Sans|Fira Mono|Fira Code|
Cascadia Code|Cascadia Mono|Carlito|Caladea|Gelasio|Arimo|Tinos|Cousine|Calibri Body|Cambria Headings|
+mn-lt|+mj-lt|+mn-ea|+mj-ea|+mn-cs|+mj-cs
""".replace("\n", "").split("|") if f.strip())


def known_font(name: str | None) -> bool:
    """A font family a computer ships with or that is widely used; any other name is free text."""
    return bool(name) and name.strip().lower() in FONT_FAMILIES
