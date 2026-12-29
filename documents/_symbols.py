"""Characters that Word and Excel show through a picture font (R3.3, R3.4, D-45). "Insert, Symbol" and Word's own
"-->" write them by their place in the font: a letter "m" in Symbol is "µ", a "\\uf0e0" in Wingdings an arrow. Read as
they are stored, "5 µg" was "5 g" in Word and "5 mg" in Excel."""

from __future__ import annotations

SYMBOL = dict(zip(map(ord, "ABCDEFGHIJKLMNOPQRSTUVWXYZ"), "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ", strict=True)) \
    | dict(zip(map(ord, "abcdefghijklmnopqrstuvwxyz"), "αβχδεφγηιϕκλµνοπθρστυϖωξψζ", strict=True)) \
    | {ord(c): c for c in "!#%&()+,./0123456789:;<=>?[]_{|} "} \
    | {0x22: "∀", 0x24: "∃", 0x27: "∋", 0x2A: "∗", 0x2D: "−", 0x40: "≅", 0x5C: "∴", 0x5E: "⊥", 0x60: "‾", 0x7E: "∼"} \
    | dict(enumerate("€ϒ′≤⁄∞ƒ♣♦♥♠↔←↑→↓°±″≥×∝∂•÷≠≡≈…", start=0xA0)) \
    | dict(enumerate("⊗⊕∅∩∪⊃⊇⊄⊂⊆∈∉∠∇®©™∏√⋅¬∧∨⇔⇐⇑⇒⇓◊", start=0xC4)) | {0xBF: "↵", 0xE5: "∑", 0xF2: "∫"}
WINGDINGS = {0x28: "☎", 0x2A: "✉", 0x4A: "☺", 0x4B: "😐", 0x4C: "☹", 0x6C: "●", 0x6D: "❍", 0x6E: "■", 0x6F: "□", 0x71: "❑",
             0x72: "❒", 0x75: "◆", 0x76: "❖", 0x9F: "•", 0xA7: "▪", 0xA8: "☐", 0xD8: "➢", 0xDF: "←", 0xE0: "→", 0xE1: "↑",
             0xE2: "↓", 0xE8: "➔", 0xEF: "⇦", 0xF0: "⇨", 0xF1: "⇧", 0xF2: "⇩", 0xFB: "✗", 0xFC: "✓", 0xFD: "☒", 0xFE: "☑"}
WINGDINGS_2 = {0x4F: "✗", 0x50: "✓", 0x51: "☒", 0x52: "☑", 0x53: "☒", 0x54: "☒", 0xA3: "☐"}
_FONTS = {"symbol": SYMBOL, "wingdings": WINGDINGS, "wingdings 2": WINGDINGS_2}
UNKNOWN = "\ufffd"                      # a sign is there that this app cannot name: seen, never left out silently


def shown(text: str, font: str | None) -> str:
    """`text` as its font shows it, as many characters as before; as it is in any font but those three."""
    table = _FONTS.get((font or "").strip().lower())
    if table is None:
        return text
    return "".join(table.get(ord(ch) - 0xF000 if 0xF000 <= ord(ch) <= 0xF0FF else ord(ch), ch) for ch in text)


def symbol(font: str | None, char: str | None) -> str:
    """The character of Word's <w:sym>, by its font and its place in it ("Symbol", "F06D")."""
    try:
        code = int(char or "", 16)
    except ValueError:
        return UNKNOWN
    if not 0x20 <= code <= 0xFFFF or 0xD800 <= code <= 0xDFFF:
        return UNKNOWN
    found = shown(chr(code), font)
    return UNKNOWN if 0xE000 <= ord(found[0]) <= 0xF8FF else found
