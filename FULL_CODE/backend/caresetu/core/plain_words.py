"""Plain words for medical terms in free-text advice and warning signs.

Drafted by Claude on 2026-12-14; Hindi checked by the team on 2026-12-14
(all entries below). A new entry needs the team's check again.

Used twice: the simplify prompt gives the LLM these words for terms in its
items, and the checker allows them as new English words only when the source
has the term. A term missing here stays as written.
"""

import re

# Medical term (as written, any listed spelling) -> (plain English, plain Hindi).
GLOSSARY: dict[str, tuple[str, str]] = {
    "DYSPNOEA": ("breathlessness", "सांस फूलना"),
    "DYSPNEA": ("breathlessness", "सांस फूलना"),
    "ORTHOPNOEA": ("breathlessness when lying down", "लेटने पर सांस फूलना"),
    "ORTHOPNEA": ("breathlessness when lying down", "लेटने पर सांस फूलना"),
    "SOMNOLENCE": ("very sleepy", "बहुत ज़्यादा नींद आना"),
    "SENSORIUM": ("confused or less alert", "उलझन या कम होश"),
    "HAEMOPTYSIS": ("coughing up blood", "खांसी में खून आना"),
    "HEMOPTYSIS": ("coughing up blood", "खांसी में खून आना"),
    "HAEMATEMESIS": ("vomiting blood", "खून की उल्टी"),
    "HEMATEMESIS": ("vomiting blood", "खून की उल्टी"),
    "MELENA": ("black, tarry stools", "काला, चिपचिपा मल"),
    "MALENA": ("black, tarry stools", "काला, चिपचिपा मल"),
    "MELAENA": ("black, tarry stools", "काला, चिपचिपा मल"),
    "OEDEMA": ("swelling", "सूजन"),
    "EDEMA": ("swelling", "सूजन"),
    "PEDAL": ("feet", "पैरों"),
    "SYNCOPE": ("fainting", "बेहोश होना"),
    "GIDDINESS": ("dizziness", "चक्कर आना"),
    "PALPITATIONS": ("fast or pounding heartbeat", "दिल की धड़कन तेज़ होना"),
    "DIAPHORESIS": ("heavy sweating", "बहुत पसीना आना"),
    "OLIGURIA": ("passing much less urine", "बहुत कम पेशाब आना"),
    "HYPOGLYCAEMIA": ("low blood sugar", "शुगर कम होना"),
    "HYPOGLYCEMIA": ("low blood sugar", "शुगर कम होना"),
    "PYREXIA": ("fever", "बुखार"),
    "DYSURIA": ("pain or burning while passing urine", "पेशाब में दर्द या जलन"),
    # Added 2026-12-14: the words that kept full-run lines above Class 8.
    "ABDOMINAL": ("stomach", "पेट"),
    "PERSISTENT": ("that keeps going", "लगातार"),  # no "not": negation check
    "RECURRENT": ("again and again", "बार-बार"),
    "SUBLINGUAL": ("under the tongue", "जीभ के नीचे"),
    "DISCOLORATION": ("colour change", "रंग बदलना"),
    "DISCOLOURATION": ("colour change", "रंग बदलना"),
    "ORAL FLUIDS": ("drinks", "पीने की चीज़ें"),
    "DISTENSION": ("bloating", "पेट फूलना"),
    "DISTENTION": ("bloating", "पेट फूलना"),
    "DEFECATION": ("passing stools", "शौच"),
    "DEFAECATION": ("passing stools", "शौच"),
}


def whole_term(text: str) -> tuple[str, str] | None:
    """(English, Hindi) when the text is one glossary term and nothing else."""
    found = GLOSSARY.get(text.strip(" .").upper())
    return (found[0][0].upper() + found[0][1:], found[1]) if found else None


def terms_in(text: str) -> list[str]:
    """The glossary terms written in text, in glossary order."""
    words = " ".join(re.findall("[A-Z]+", text.upper()))
    return [term for term in GLOSSARY if re.search(rf"\b{term}\b", words)]
