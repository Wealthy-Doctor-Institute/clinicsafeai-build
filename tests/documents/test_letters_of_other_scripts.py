"""R3.2, invariant 7: a text file whose letters cannot be read for certain is refused with the way on; it is never shared with its
names as garbled letters that can be turned back (bug hunt of 2027-01-01). Invented people only."""

import pytest

from documents._text import decode
from documents.csv_adapter import CsvAdapter
from documents.inventory import UNREADABLE_ENCODING
from documents.restore import FileRestore
from documents.txt_adapter import TxtAdapter

NOTE = {
    "gbk": "患者：李娜\n病历号：4482913\n诊断：痛风，性别：女\n", "gb18030": "Patient: 李娜  MRN: 4482913\n", "big5": "病人：陳美玲\n診斷：痛風，門診追蹤\n",
    "euc-kr": "환자: 김민수\n진단: 통풍\n", "cp1251": "Пациент: Анна Петрова\nДиагноз: подагра\n", "cp1253": "Ασθενής: Μαρία Παππά\n",
    "shift_jis": "患者：田中さくら　診断：痛風です。経過は良好です。\n",
}
WESTERN = [
    "Patient : Zoé Lefèvre, née à Besançon. « L’été », a-t-elle dit… Traitement : 15 mg.\n", "Müller, Jörg – Größe 1,80 m; Übergewicht, heißt „Öztürk“\n",
    "José Muñoz Ibáñez, 82 años, señaló dolor; mañana revisión.\n", "••••  ————  °°°° ¯¯¯¯  ½¼¾ José\n", "\xa0\xa0\xa0\xa0\xa0Name:\xa0\xa0\xa0\xa0Åse Øystein Ærø\n",
    "ÄÖÜß is in this alphabet: é è ê ë à â î ï ô û ù ç ñ ã õ å ø æ and more: é è ê\n", "No accents, 20 °C …\n", "“Quoted” – it’s fine…”\n",
]


@pytest.mark.parametrize("encoding", NOTE)
def test_r32_letters_of_another_script_are_not_guessed(encoding):
    data = NOTE[encoding].encode(encoding)
    for adapter in (TxtAdapter(), CsvAdapter()):
        document = adapter.read(data, "d")
        assert not document.units and UNREADABLE_ENCODING in document.unsupported
    with pytest.raises(ValueError):
        FileRestore().restore(data, "txt", lambda token: None)


@pytest.mark.parametrize("encoding", NOTE)
def test_r32_the_same_text_is_read_when_saved_as_utf_8(encoding):
    for saved in ("utf-8", "utf-8-sig", "utf-16"):
        assert decode(NOTE[encoding].encode(saved))[0] == NOTE[encoding]


@pytest.mark.parametrize("text", WESTERN)
def test_r32_western_letters_of_old_windows_are_read(text):
    assert decode(text.encode("cp1252"))[0] == text and decode((text * 300).encode("cp1252"))[0] == text * 300
