"""Hindi phrase bank for the code-built lines (no LLM).

Drafted by Claude; checked by a team member on 2026-12-13 (no changes). Any
change here needs the same check again. Keys match the dicts in english.py. Digits stay
0-9 so every number can be compared with the English line.
"""

from caresetu.core.schema import Frequency, MedAction, Subject

NOT_SPECIFIED_HI = "डिस्चार्ज पर्चे में नहीं लिखा है"
ZERO_DAYS_HI = "डिस्चार्ज पर्चे में साफ़ नहीं है (0 लिखा है)"
FOLLOW_UP_HI = "अगली जाँच: "  # 2026-12-14, NOT YET CHECKED by a team member

FREQUENCY = {
    Frequency.OD: "दिन में एक बार",
    Frequency.BD: "दिन में दो बार",
    Frequency.TDS: "दिन में तीन बार",
    Frequency.QID: "दिन में चार बार",
    Frequency.HS: "रात को सोने से पहले",
    Frequency.SOS: "ज़रूरत होने पर ही",
}
ACTION = {
    MedAction.START: "यह दवाई शुरू करें",
    MedAction.CONTINUE: "यह दवाई लेते रहें",
    MedAction.STOP: "यह दवाई बंद कर दें",
    MedAction.HOLD: "अभी यह दवाई न लें",
    MedAction.PRN_SOS: "ज़रूरत होने पर ही लें",
}
VERB = {
    "tablet": "खाएं",
    "capsule": "खाएं",
    "syrup": "पिएं",
    "drops": "डालें",
    "inhaler": "लें",
    "cream": "लगाएं",
    "injection": "लगाएं",
}
SUBJECT = {
    Subject.PATIENT: "",
    Subject.MOTHER: "माँ के लिए: ",
    Subject.BABY: "बच्चे के लिए: ",
}
SLOT = {"Morning": "सुबह", "Noon": "दोपहर", "Evening": "शाम", "Night": "रात"}

_MEAL = {
    "FOOD": "खाना खाने",
    "MEAL": "खाना खाने",
    "MEALS": "खाना खाने",
    "BREAKFAST": "नाश्ते",
    "LUNCH": "दोपहर के खाने",
    "DINNER": "रात के खाने",
}
# Written timing words; covers everything core/rules.py TIMING can find.
TIMING = {
    **{f"BEFORE {k}": f"{v} से पहले" for k, v in _MEAL.items()},
    **{f"AFTER {k}": f"{v} के बाद" for k, v in _MEAL.items()},
    "WITH FOOD": "खाने के साथ",
    "WITH MEAL": "खाने के साथ",
    "WITH MEALS": "खाने के साथ",
    "EMPTY STOMACH": "खाली पेट",
    "AT NIGHT": "रात को",
    "MORNING": "सुबह",
    "NIGHT": "रात",
}
# "AFTER 7 DAYS" -> "7 दिन बाद"
AFTER_UNIT = {
    "DAY": "दिन",
    "DAYS": "दिन",
    "WEEK": "हफ़्ते",
    "WEEKS": "हफ़्ते",
    "MONTH": "महीने",
    "MONTHS": "महीने",
}
# Hindi unit words: used for the displayed dose ("1 TAB" -> "1 (एक) गोली") and
# for tts_text. The number itself never changes.
TTS_UNIT = {
    "TAB": "गोली",
    "TABS": "गोली",
    "CAP": "कैप्सूल",
    "CAPS": "कैप्सूल",
    "MG": "मिलीग्राम",
    "MCG": "माइक्रोग्राम",
    "GM": "ग्राम",
    "ML": "मिलीलीटर",
    "UNIT": "यूनिट",
    "UNITS": "यूनिट",
    "IU": "इंटरनेशनल यूनिट",
    "PUFF": "पफ",
    "PUFFS": "पफ",
    "DROP": "बूंद",
    "DROPS": "बूंद",
    "SPRAY": "स्प्रे",
    "SPRAYS": "स्प्रे",
}
# Added 2026-12-13, checked by a team member the same day: number words shown beside the
# digit in a dose ("2 (दो) गोली"), and the note for a tablet dose given only in
# mg (never turned into a count of tablets).
NUMBER_WORD = {
    "1": "एक",
    "2": "दो",
    "3": "तीन",
    "4": "चार",
    "5": "पाँच",
    "6": "छह",
    "7": "सात",
    "8": "आठ",
    "9": "नौ",
    "10": "दस",
}
MG_ONLY_HI = {
    "tablet": "(कितनी गोली, यह नहीं लिखा)",
    "capsule": "(कितने कैप्सूल, यह नहीं लिखा)",
}

# Added 2026-12-14 for hospital shorthand in the medicine table, checked by a
# team member the same day (no changes).
NOT_DAILY_HI = {"WEEKLY": "हफ़्ते में एक बार", "ALTERNATE": "एक दिन छोड़कर"}
ROUTE_HI = {"S/C": "त्वचा के नीचे इंजेक्शन लगाएं", "S/L": "जीभ के नीचे रखें"}
KEEP_TAKING_HI = "लेते रहें (कब तक, यह नहीं लिखा)"
TIMES_HI = ("सुबह", "दोपहर", "रात को")
