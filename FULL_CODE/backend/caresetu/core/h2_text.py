"""Plain English + Hindi care plan for an H2Plan, from templates only (no AI).

Medicine names, doses, numbers and dates stay in Latin script with Western
digits, in both languages. Every other phrase comes from a fixed table; a
phrase with no table entry is kept as written and listed in `review` so a
human checks it. Nothing is guessed.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from caresetu.core.h2 import H2Plan, Med
from caresetu.core.readability import en_grade

_BANK = json.loads(
    Path(__file__).with_name("h2_phrases.json").read_text(encoding="utf-8")
)
ADVICE: dict[str, list[str]] = _BANK["advice"]
PURPOSE: dict[str, list[str]] = _BANK["purpose"]

# --- medicine phrases -------------------------------------------------------------

FREQ = {
    "OD": ("once a day", "दिन में 1 बार"),
    "BD": ("twice a day", "दिन में 2 बार"),
    "TDS": ("3 times a day", "दिन में 3 बार"),
    "QID": ("4 times a day", "दिन में 4 बार"),
    "HS": ("once a day at bedtime", "दिन में 1 बार, रात को सोते समय"),
    "WEEKLY": ("once a week", "हफ़्ते में 1 बार"),
    "SOS": ("only when needed", "सिर्फ़ ज़रूरत पड़ने पर"),
}
SLOT_NAMES = [
    ("in the morning", "सुबह"),
    ("in the afternoon", "दोपहर"),
    ("at night", "रात"),
]

# (regex over the timing + extra text, kind, English, Hindi); {0} {1} = the regex groups.
# kind "when" joins the take-sentence; "note" becomes its own bullet.
PARTS: list[tuple[str, str, str, str]] = [
    (
        r"under the tongue for chest pain, may repeat every (\d+) min, max (\d+)",
        "note",
        "For chest pain, put it under your tongue; you may repeat every {0} minutes, up to {1} tablets",
        "सीने में दर्द होने पर इसे जीभ के नीचे रखें; हर {0} मिनट में दोबारा ले सकते हैं, ज़्यादा से ज़्यादा {1} गोलियाँ",
    ),
    (
        r"SL for chest pain, repeat q(\d+)min, max (\d+) tabs",
        "note",
        "For chest pain, put it under your tongue; you may repeat every {0} minutes, up to {1} tablets",
        "सीने में दर्द होने पर इसे जीभ के नीचे रखें; हर {0} मिनट में दोबारा ले सकते हैं, ज़्यादा से ज़्यादा {1} गोलियाँ",
    ),
    (
        r"(?:max|not more than) (\d+) doses?(?:/day| in 24 h)",
        "note",
        "Do not take more than {0} doses in a day",
        "दिन में {0} से ज़्यादा खुराक न लें",
    ),
    (
        r"(?:max|not more than) (\d+) puffs(?:/day| in 24 h)",
        "note",
        "Do not take more than {0} puffs in a day",
        "दिन में {0} से ज़्यादा पफ़ न लें",
    ),
    (
        r"(?:30 min|½ hr) before breakfast (?:and|&) dinner",
        "when",
        "half an hour before breakfast and dinner",
        "नाश्ते और रात के खाने से आधा घंटा पहले",
    ),
    (
        r"(?:30 min|½ hr) before breakfast",
        "when",
        "half an hour before breakfast",
        "नाश्ते से आधा घंटा पहले",
    ),
    (
        r"(?:30 min|½ hr) before meals",
        "when",
        "half an hour before each meal",
        "हर खाने से आधा घंटा पहले",
    ),
    (
        r"(?:0-15|within 15) min before meals",
        "when",
        "up to 15 minutes before each meal",
        "हर खाने से 15 मिनट पहले तक",
    ),
    (r"in the morning", "when", "in the morning", "सुबह"),
    (r"at night", "when", "at night", "रात को"),
    (r"\bPC\b|after food", "when", "after food", "खाने के बाद"),
    (r"after breakfast", "when", "after breakfast", "नाश्ते के बाद"),
    (r"after lunch", "when", "after lunch", "दोपहर के खाने के बाद"),
    (r"after dinner", "when", "after dinner", "रात के खाने के बाद"),
    (r"with (?:evening meal|dinner)", "when", "with dinner", "रात के खाने के साथ"),
    (r"at bedtime", "when", "at bedtime", "रात को सोते समय"),
    (r"(?:on )?empty stomach", "when", "on an empty stomach", "खाली पेट"),
    (r"at (\d+) (?:PM|pm)(?: daily)?", "when", "at {0} pm", "रात {0} बजे"),
    (r"morning and afternoon", "when", "in the morning and afternoon", "सुबह और दोपहर"),
    (
        r"(?:on the )?same day (?:each|every) week",
        "when",
        "on the same day every week",
        "हर हफ़्ते एक ही दिन",
    ),
    (
        r"with a glass of milk|with milk",
        "when",
        "with a glass of milk",
        "एक गिलास दूध के साथ",
    ),
    (r"(?:via|with) spacer", "note", "Use it with the spacer", "स्पेसर के साथ इस्तेमाल करें"),
    (
        r"(?:via|with) rotahaler(?: device)?",
        "note",
        "Use it with the rotahaler device",
        "रोटाहेलर के साथ इस्तेमाल करें",
    ),
    (
        r"gargle after use|rinse mouth after use",
        "note",
        "Rinse your mouth with water after each use",
        "हर बार इस्तेमाल के बाद पानी से कुल्ला करें",
    ),
    (
        r"SC over abdomen|in abdominal wall",
        "note",
        "Inject it under the skin of the belly",
        "पेट की त्वचा के नीचे इंजेक्शन लगाएँ",
    ),
    (r"\bboth eyes\b|\bBE\b", "when", "in both eyes", "दोनों आँखों में"),
    (
        r"no alcohol during course",
        "note",
        "Do not drink alcohol during this course",
        "इस दवा के दौरान शराब न पिएँ",
    ),
    (r"avoid alcohol", "note", "Do not drink alcohol", "शराब न पिएँ"),
    (
        r"(?:further )?dose as per INR",
        "note",
        "The next dose will be set by your INR blood test",
        "आगे की खुराक INR खून जाँच के अनुसार तय होगी",
    ),
    (
        r"(\d+) hr gap from calcium & iron|keep (\d+) h apart from calcium / iron tablets",
        "note",
        "Keep a gap of {0} hours from calcium and iron tablets",
        "कैल्शियम और आयरन की गोलियों से {0} घंटे का अंतर रखें",
    ),
    (
        r"as per weight band|weight-band dose",
        "note",
        "The number of tablets is set by your body weight",
        "गोलियों की संख्या आपके वज़न के अनुसार तय है",
    ),
    (
        r"to complete IP of (\d+) wks|to complete (\d+) weeks of intensive phase",
        "note",
        "Take it to finish the first {0} weeks of TB treatment (intensive phase)",
        "TB इलाज के पहले {0} हफ़्ते (शुरुआती गहन इलाज) पूरे करने के लिए लें",
    ),
    (
        r"(?:then )?review for (?:continuation phase|CP thereafter)",
        "note",
        "After that, the doctor will decide the next phase of treatment",
        "उसके बाद डॉक्टर इलाज का अगला चरण तय करेंगे",
    ),
]
SOS_FOR = [
    (
        r"for (?:fever or pain|fever / pain)",
        "when you have fever or pain",
        "बुखार या दर्द होने पर",
    ),
    (r"for severe pain(?: only)?", "when you have severe pain", "तेज़ दर्द होने पर"),
    (r"for chest pain", "when you have chest pain", "सीने में दर्द होने पर"),
    (
        r"for (?:wheeze or breathlessness|breathlessness / wheeze)",
        "when you are breathless or wheezing",
        "सांस फूलने या घरघराहट होने पर",
    ),
    (
        r"for (?:nausea / vomiting|nausea or vomiting)",
        "when you feel like vomiting or are vomiting",
        "जी मिचलाने या उल्टी होने पर",
    ),
    (r"for pain", "when you have pain", "दर्द होने पर"),
    (r"for fever", "when you have fever", "बुखार होने पर"),
]
STOP_REASONS = {
    "since started on insulin": ("you are now on insulin", "अब आप इंसुलिन ले रहे हैं"),
    "now on insulin": ("you are now on insulin", "अब आप इंसुलिन ले रहे हैं"),
    "antenatal aspirin - not needed after delivery": (
        "it was for pregnancy; not needed after delivery",
        "यह गर्भावस्था के लिए थी; डिलीवरी के बाद ज़रूरत नहीं",
    ),
    "low-dose aspirin of pregnancy - stop after delivery": (
        "it was for pregnancy; stop after delivery",
        "यह गर्भावस्था के लिए थी; डिलीवरी के बाद बंद करें",
    ),
    "NSAID - avoid in heart disease": (
        "this painkiller is not safe with heart disease",
        "यह दर्द की दवा दिल की बीमारी में सुरक्षित नहीं है",
    ),
    "not to be restarted (euglycaemic DKA risk)": (
        "do not start it again: it can cause a dangerous acid build-up in the blood (DKA)",
        "इसे दोबारा शुरू न करें: इससे खून में ख़तरनाक एसिड (DKA) बन सकता है",
    ),
    "risk of ketoacidosis - do not restart": (
        "do not start it again: it can cause a dangerous acid build-up in the blood (DKA)",
        "इसे दोबारा शुरू न करें: इससे खून में ख़तरनाक एसिड (DKA) बन सकता है",
    ),
    "contraindicated in HFrEF": (
        "it is not safe for a weak heart",
        "कमज़ोर दिल में यह सुरक्षित नहीं है",
    ),
    "not suitable in weak heart (low EF)": (
        "it is not safe for a weak heart",
        "कमज़ोर दिल में यह सुरक्षित नहीं है",
    ),
    "not safe with heart disease": (
        "it is not safe with heart disease",
        "दिल की बीमारी में यह सुरक्षित नहीं है",
    ),
    "not required post delivery": (
        "not needed after delivery",
        "डिलीवरी के बाद ज़रूरत नहीं",
    ),
    "GDM - not needed after delivery": (
        "it was for diabetes in pregnancy; not needed after delivery",
        "यह गर्भावस्था की शुगर के लिए थी; डिलीवरी के बाद ज़रूरत नहीं",
    ),
    "risk of low sugar": ("it can make your sugar too low", "इससे शुगर बहुत कम हो सकती है"),
    "hypoglycaemia risk": (
        "it can make your sugar too low",
        "इससे शुगर बहुत कम हो सकती है",
    ),
    "switched to Ticagrelor": (
        "it has been replaced by Ticagrelor",
        "इसकी जगह अब Ticagrelor दी गई है",
    ),
    "replaced by Ticagrelor": (
        "it has been replaced by Ticagrelor",
        "इसकी जगह अब Ticagrelor दी गई है",
    ),
    "since started on anticoagulant": (
        "you are now on a blood thinner",
        "अब आप खून पतला करने वाली दवा ले रहे हैं",
    ),
    "now on anticoagulant": (
        "you are now on a blood thinner",
        "अब आप खून पतला करने वाली दवा ले रहे हैं",
    ),
    "can precipitate bronchospasm": (
        "it can tighten the airways",
        "इससे सांस की नलियाँ सिकुड़ सकती हैं",
    ),
    "worsens asthma": ("it can make asthma worse", "इससे दमा बढ़ सकता है"),
    "": ("", ""),
}
CONDITIONS = {
    "HTN": ("high blood pressure", "हाई ब्लड प्रेशर"),
    "T2DM": ("diabetes", "शुगर (डायबिटीज़)"),
    "hypothyroidism": ("thyroid", "थायरॉइड"),
    "BPH": ("prostate", "प्रोस्टेट"),
    "glaucoma": ("glaucoma (eye pressure)", "काला मोतिया (ग्लूकोमा)"),
    "dyslipidaemia": ("high cholesterol", "हाई कोलेस्ट्रॉल"),
}

# --- follow-up phrases ------------------------------------------------------------

CLINICS = {
    "Heart Failure Clinic, Cardiology OPD": (
        "Heart Failure Clinic (heart OPD)",
        "हार्ट फ़ेलियर क्लिनिक (दिल की ओपीडी)",
    ),
    "HF clinic (Cardiology OPD)": (
        "Heart Failure Clinic (heart OPD)",
        "हार्ट फ़ेलियर क्लिनिक (दिल की ओपीडी)",
    ),
    "Diabetes Clinic (Medicine OPD)": (
        "Diabetes Clinic (Medicine OPD)",
        "डायबिटीज़ क्लिनिक (मेडिसिन ओपीडी)",
    ),
    "DM clinic, Medicine OPD": (
        "Diabetes Clinic (Medicine OPD)",
        "डायबिटीज़ क्लिनिक (मेडिसिन ओपीडी)",
    ),
    "Pulmonary Medicine (Chest) OPD": ("Chest (lung) OPD", "छाती रोग ओपीडी"),
    "Obstetrics & Gynaecology OPD": (
        "Women's (Obstetrics & Gynaecology) OPD",
        "स्त्री रोग ओपीडी",
    ),
    "TB clinic (DOTS centre)": ("TB clinic (DOTS centre)", "टीबी क्लिनिक (DOTS सेंटर)"),
    "DOTS centre / TB clinic": ("TB clinic (DOTS centre)", "टीबी क्लिनिक (DOTS सेंटर)"),
    "General Surgery OPD": ("Surgery OPD", "सर्जरी ओपीडी"),
    "Gen. Medicine OPD": ("Medicine OPD", "मेडिसिन ओपीडी"),
    "Paediatric immunisation clinic": (
        "Children's vaccination clinic",
        "बच्चों का टीकाकरण क्लिनिक",
    ),
    "Paediatric immunisation": (
        "Children's vaccination clinic",
        "बच्चों का टीकाकरण क्लिनिक",
    ),
    "Immunisation clinic (Paediatrics)": (
        "Children's vaccination clinic",
        "बच्चों का टीकाकरण क्लिनिक",
    ),
    "Immunisation clinic": ("Vaccination clinic", "टीकाकरण क्लिनिक"),
    "Physiotherapy Dept.": ("Physiotherapy department", "फ़िज़ियोथेरेपी विभाग"),
    "Physiotherapy OPD": ("Physiotherapy OPD", "फ़िज़ियोथेरेपी ओपीडी"),
    "Hospital laboratory": ("hospital laboratory", "अस्पताल की लैब"),
    "Central lab": ("central laboratory", "सेंट्रल लैब"),
    "Cardiology OPD": ("Heart (Cardiology) OPD", "दिल की ओपीडी"),
    "Orthopaedics OPD": ("Bone (Orthopaedics) OPD", "हड्डी रोग ओपीडी"),
    "Ortho OPD": ("Bone (Orthopaedics) OPD", "हड्डी रोग ओपीडी"),
    "OBG OPD": ("Women's (Obstetrics & Gynaecology) OPD", "स्त्री रोग ओपीडी"),
    "Medicine OPD": ("Medicine OPD", "मेडिसिन ओपीडी"),
    "Surgery OPD": ("Surgery OPD", "सर्जरी ओपीडी"),
    "Chest OPD": ("Chest (lung) OPD", "छाती रोग ओपीडी"),
}
VISITS = [
    (
        r"Review with reports",
        "Check-up with your test reports",
        "जाँच रिपोर्ट लेकर डॉक्टर को दिखाएँ",
    ),
    (r"Removal of sutures|Suture removal", "Removal of stitches", "टांके निकलवाने हैं"),
    (
        r"Removal of skin staples \+ wound inspection|Staple removal and wound check",
        "Removal of skin staples and wound check",
        "स्टेपल निकलवाने और घाव की जाँच",
    ),
    (
        r"Postnatal check-up \(6 weeks\)|PNC visit at 6 weeks",
        "Check-up 6 weeks after delivery",
        "डिलीवरी के 6 हफ़्ते बाद की जाँच",
    ),
    (
        r"Review with (?:sugar|SMBG) chart",
        "Check-up; bring your sugar chart",
        "शुगर चार्ट लेकर डॉक्टर को दिखाएँ",
    ),
    (r"Wound (?:check|inspection)", "Wound check", "घाव की जाँच"),
    (
        r"Review with (?:HPE|histopathology) report",
        "Check-up with the biopsy (tissue test) report",
        "बायोप्सी (टिश्यू जाँच) की रिपोर्ट लेकर डॉक्टर को दिखाएँ",
    ),
    (
        r"Review with check X-ray|Check X-ray and review",
        "X-ray and check-up",
        "एक्स-रे और जाँच",
    ),
    (
        r"Review with LFT|LFT and review",
        "Liver blood test (LFT) and check-up",
        "लिवर की खून जाँच (LFT) और डॉक्टर को दिखाना",
    ),
    (
        r"Sputum AFB at end of IP|Sputum examination at end of intensive phase",
        "Sputum (phlegm) test at the end of the first phase of TB treatment",
        "TB इलाज के पहले चरण के अंत में बलगम की जाँच",
    ),
    (
        r"Review with HbA1c|HbA1c and review",
        "HbA1c (3-month sugar) test and check-up",
        "HbA1c (3 महीने की शुगर) जाँच और डॉक्टर को दिखाना",
    ),
    (
        r"BP review with home BP chart|Review with BP chart",
        "Blood pressure check; bring your home BP chart",
        "ब्लड प्रेशर जाँच; घर का BP चार्ट साथ लाएँ",
    ),
    (
        r"Spirometry \(PFT\)|PFT / spirometry",
        "Breathing test (spirometry)",
        "सांस की जाँच (स्पाइरोमेट्री)",
    ),
    (r"Physiotherapy session|Physiotherapy", "Physiotherapy session", "फ़िज़ियोथेरेपी सत्र"),
    (
        r"75 g OGTT(?: \(glucose tolerance test\))?",
        "75 g sugar test (OGTT)",
        "75 g ग्लूकोज़ वाली शुगर जाँच (OGTT)",
    ),
    (
        r"2D Echo \+ review|Repeat 2D Echo and review",
        "Heart scan (2D Echo) and check-up",
        "दिल की जाँच (2D Echo) और डॉक्टर को दिखाना",
    ),
    (
        r"(?:Get )?(?:Fasting lipid profile|Lipid profile \(fasting\))(?: done)?",
        "Fasting cholesterol blood test",
        "खाली पेट कोलेस्ट्रॉल की खून जाँच",
    ),
    (r"Repeat chest X-ray|Repeat CXR", "Chest X-ray again", "छाती का एक्स-रे दोबारा"),
    (
        r"Infant immunisation - 6 week dose|Baby's 6-week vaccines",
        "Baby's 6-week vaccines",
        "बच्चे के 6 हफ़्ते वाले टीके",
    ),
    (
        r"(?:Get )?(?:RFT \+ S\. electrolytes|S\. Creatinine and electrolytes \(Na, K\))(?: done)?",
        "Kidney and salts blood test",
        "किडनी और नमक (इलेक्ट्रोलाइट) की खून जाँच",
    ),
    (r"(?:Get )?(?:PT/INR check|INR test)(?: done)?", "INR blood test", "INR खून जाँच"),
]
REPORTS = {
    "Hb": ("Hb (haemoglobin) report", "Hb (हीमोग्लोबिन) रिपोर्ट"),
    "S. Creatinine": ("creatinine (kidney) report", "क्रिएटिनिन (किडनी) रिपोर्ट"),
    "ECG": ("ECG", "ECG"),
    "CBC": ("CBC (blood count) report", "CBC (खून की जाँच) रिपोर्ट"),
    "S. Electrolytes": ("electrolytes (salts) report", "इलेक्ट्रोलाइट (नमक) रिपोर्ट"),
    "FBS": ("fasting sugar report", "खाली पेट शुगर रिपोर्ट"),
    "PPBS": ("after-meal sugar report", "खाने के बाद की शुगर रिपोर्ट"),
    "Weight chart": ("weight chart", "वज़न का चार्ट"),
    "Urine routine": ("urine test report", "पेशाब जाँच रिपोर्ट"),
    "X-ray": ("X-ray", "एक्स-रे"),
    "INR": ("INR report", "INR रिपोर्ट"),
}
HI_MONTHS = [
    "जनवरी",
    "फ़रवरी",
    "मार्च",
    "अप्रैल",
    "मई",
    "जून",
    "जुलाई",
    "अगस्त",
    "सितंबर",
    "अक्टूबर",
    "नवंबर",
    "दिसंबर",
]
HI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HEAD = {
    "title": (
        "MY CARE PLAN - Chandrapuri District Hospital",
        "मेरी देखभाल योजना - चंद्रपुरी जिला अस्पताल",
    ),
    "meds": (
        "YOUR MEDICINES (take exactly as written)",
        "आपकी दवाइयाँ (ठीक वैसे ही लें जैसा लिखा है)",
    ),
    "stop": ("MEDICINES TO STOP", "ये दवाइयाँ बंद करें"),
    "warn": (
        "GO TO HOSPITAL IMMEDIATELY IF YOU HAVE ANY OF THESE",
        "इनमें से कुछ भी हो तो तुरंत अस्पताल जाएँ",
    ),
    "diet": ("FOOD", "खाना"),
    "activity": ("ACTIVITY", "चलना-फिरना और काम"),
    "wound_care": ("WOUND CARE", "घाव की देखभाल"),
    "other_advice": ("OTHER ADVICE", "अन्य सलाह"),
    "fu": ("YOUR NEXT HOSPITAL VISITS", "अगली बार अस्पताल कब आना है"),
    "end": (
        (
            "In an emergency, go to the Casualty of Chandrapuri District Hospital (open 24 hours).\n"
            "If anything here is unclear, ask your doctor or nurse before changing any medicine."
        ),
        (
            "इमरजेंसी में चंद्रपुरी जिला अस्पताल की कैज़ुअल्टी (24 घंटे खुली) में जाएँ।\n"
            "अगर कुछ भी समझ न आए, तो कोई भी दवा बदलने से पहले अपने डॉक्टर या नर्स से पूछें।"
        ),
    ),
}


@dataclass
class Sheet:
    en: str
    hi: str
    how_to_take: list[str]  # one English sentence per medicine
    lists: dict[str, list[str]]  # plain English warning_signs / diet / ...
    review: list[str] = field(default_factory=list)


def _fill(t: str, nums: list[str]) -> str:
    out = t.format(*nums)
    return re.sub(
        r"\b(\d+) (\w+)\(s\)",
        lambda m: m.group(1) + " " + m.group(2) + ("" if m.group(1) == "1" else "s"),
        out,
    )


def advice(line: str, review: list[str]) -> tuple[str, str]:
    nums = re.findall(r"\d+(?:\.\d+)?", line)
    hit = ADVICE.get(re.sub(r"\d+(?:\.\d+)?", "#", line.strip()))
    if hit is None:
        review.append(f"advice line has no plain wording yet: {line}")
        return line, line
    return _fill(hit[0], nums), _fill(hit[1], nums)


def _parts(text: str, review: list[str], what: str) -> list[tuple[str, str, str]]:
    """-> (kind, en, hi) for each known phrase in text; leftovers go to review."""
    out = []
    rest = text
    for rx, kind, en, hi in PARTS:
        m = re.search(rx, rest)
        if m:
            nums = [g for g in m.groups() if g]
            out.append((m.start(), kind, en.format(*nums), hi.format(*nums)))
            rest = rest[: m.start()] + " " * len(m.group(0)) + rest[m.end() :]
    left = re.sub(r"[\s;,.&]+|\band\b|\bdaily\b|\bthen\b", "", rest)
    if left:
        review.append(f"{what}: words not explained: {rest.strip()}")
    return [(k, e, h) for _, k, e, h in sorted(out)]


def _dose_en(d: str) -> str:
    d = re.sub(r"(\d)\s*U\b", r"\1 units", d)
    d = re.sub(r"\btabs\b", "tablets", d)
    d = re.sub(r"\btab\b", "tablet", d)
    return re.sub(r"\bcap\b", "capsule", d)


def _dose_hi(d: str) -> str:
    d = _dose_en(d)
    m = re.fullmatch(r"½ tablet of (.+)", d)
    if m:
        return f"{m.group(1)} की आधी (½) गोली"
    m = re.fullmatch(r"(.+?) before breakfast, (.+?) before dinner", d)
    if m:
        return f"नाश्ते से पहले {m.group(1)}, रात के खाने से पहले {m.group(2)}"
    for en, hi in [
        (r"\btablets?\b", "गोली"),
        (r"\bpuffs?\b", "पफ़"),
        (r"\bdrops?\b", "बूंद"),
        (r"\bsachets?\b", "पाउच"),
        (r"\brotacaps?\b", "रोटाकैप"),
        (r"\bcapsules?\b", "कैप्सूल"),
        (r"\bthen\b", "फिर"),
    ]:
        d = re.sub(en, hi, d)
    return d


def _slots(slots: str) -> tuple[str, str]:
    parts = slots.split("-")[:3]
    if len(parts) != 3:
        return "", ""
    on = [(n, SLOT_NAMES[i]) for i, n in enumerate(parts) if n not in ("0", "")]
    if all(n == "1" for n, _ in on):
        en = " and ".join(s[0] for _, s in on)
        hi = " और ".join(s[1] for _, s in on)
        return f"({en})", f"({hi})"
    en = ", ".join(f"{n} {s[0]}" for n, s in on)
    hi = ", ".join(f"{s[1]} {n}" for n, s in on)
    return f"({en})", f"({hi})"


def _duration(d: str) -> tuple[str, str]:
    """-> (English phrase, Hindi clause)."""
    if not d:
        return "", ""
    if d == "lifelong":
        return (
            "every day for life; do not stop on your own",
            "जीवन भर रोज़ लें; अपने आप बंद न करें",
        )
    if d == "till next review":
        return "until your next check-up", "अगली जाँच तक जारी रखें"
    m = re.fullmatch(r"(\d+) (day|week|month|year)s?", d)
    if m:
        hi = {"day": "दिन", "week": "हफ़्ते", "month": "महीने", "year": "साल"}[m.group(2)]
        return f"for {d}", f"{m.group(1)} {hi} तक जारी रखें"
    return f"for {d}", f"{d} तक जारी रखें"


def _verb(med: Med) -> tuple[str, str]:
    if med.form == "injection":
        return "Inject", "इंजेक्शन लगाएँ"
    if med.form == "eye drops":
        return "Put", "डालें"
    if med.form == "ointment":
        return "Apply", "लगाएँ"
    return "Take", "लें"


def medicine_lines(med: Med, review: list[str]) -> tuple[str, list[str], list[str]]:
    """-> (how_to_take sentence, English bullets, Hindi bullets)."""
    verb_en, verb_hi = _verb(med)
    parts = _parts(" ; ".join([med.timing] + med.extras), review, med.name)
    when_en = ", ".join(e for k, e, _ in parts if k == "when")
    when_hi = ", ".join(h for k, _, h in parts if k == "when")
    notes = [(e, h) for k, e, h in parts if k == "note"]
    if med.taper:
        steps_en, steps_hi = [], []
        for dose, code, dur in med.taper:
            f_en, f_hi = FREQ.get(code, ("", ""))
            steps_en.append(f"{dose} {f_en} for {dur}".replace("  ", " "))
            steps_hi.append(
                f"{dur.replace('days', 'दिन').replace('day', 'दिन')} तक {dose} {f_hi}".replace(
                    "  ", " "
                )
            )
        en = f"{verb_en} " + ", then ".join(steps_en) + ", then stop."
        hi = ", फिर ".join(steps_hi) + f" {verb_hi}, फिर बंद कर दें।"
        if when_en:
            en += f" Take it {when_en}."
            hi += f" इसे {when_hi} लें।"
    else:
        f_en, f_hi = FREQ.get(med.freq_code or "", ("", ""))
        if not f_en:
            review.append(f"{med.name}: how often is not written")
        s_en, s_hi = _slots(med.slots) if med.slots else ("", "")
        if med.freq_code == "HS" or (
            when_en and not re.search(r"[^01-]", med.slots or "")
        ):
            s_en, s_hi = (
                "",
                "",
            )  # 'at bedtime (night)', '(afternoon), after lunch': the slot says nothing new
        d_en, d_hi = _duration(med.duration)
        dose_en, dose_hi = _dose_en(med.dose), _dose_hi(med.dose)
        if med.freq_code == "SOS":
            sos = next(
                ((e, h) for rx, e, h in SOS_FOR if re.fullmatch(rx, med.sos_for)), None
            )
            if med.sos_for and sos is None:
                review.append(
                    f"{med.name}: 'when needed' reason not explained: {med.sos_for}"
                )
            sos_en, sos_hi = sos or ("", "")
            en = (
                f"{verb_en} {dose_en} only {sos_en}"
                if sos_en
                else f"{verb_en} {dose_en} only when needed"
            )
            hi = (
                f"सिर्फ़ {sos_hi}: {dose_hi} {verb_hi}"
                if sos_hi
                else f"सिर्फ़ ज़रूरत पड़ने पर: {dose_hi} {verb_hi}"
            )
            if when_en:
                en += f", {when_en}"
                hi = f"{when_hi}, " + hi
            en, hi = en + ".", hi + "।"
        else:
            bits_en = (
                [f"{f_en} {s_en}".strip()]
                + ([when_en] if when_en else [])
                + ([d_en] if d_en else [])
            )
            en = f"{verb_en} {dose_en} " + ", ".join(b for b in bits_en if b) + "."
            head_hi = ", ".join(b for b in [f"{f_hi} {s_hi}".strip(), when_hi] if b)
            hi = f"{head_hi}: {dose_hi} {verb_hi}" + (f"; {d_hi}" if d_hi else "") + "।"
    bullets_en = [en] + [n[0] + "." for n in notes]
    bullets_hi = [hi] + [n[1] + "।" for n in notes]
    if med.generic in PURPOSE:
        p_en, p_hi = PURPOSE[med.generic]
        bullets_en.append(f"What it is for: {p_en.rstrip('.')}.")
        bullets_hi.append(f"यह किसलिए है: {p_hi.rstrip('।')}।")
    return en, bullets_en, bullets_hi


def _visit(purpose: str, review: list[str]) -> tuple[str, str]:
    s = re.sub(r"\s+", " ", purpose).strip(" .-;")
    for rx, en, hi in VISITS:
        if re.fullmatch(rx, s):
            return en, hi
    if s:
        review.append(f"follow-up reason not explained: {s}")
    return s, s


def follow_up(line: str, iso: str, review: list[str]) -> tuple[str, str, str, str]:
    """-> (English line, Hindi line, clinic as written, reason as written)."""
    s = re.sub(r"\((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\)", " ", line)
    from caresetu.core.h2 import dates_in

    for m, _ in reversed(dates_in(s)):
        s = s[: m.start()] + " " + s[m.end() :]
    bring: list[str] = []
    b = re.search(r"[;.]?\s*(?:bring reports|Please bring)\s*:\s*(.+?)\.?\s*$", s)
    if b:
        bring = [
            x.strip() for x in re.split(r",\s*|\s+and\s+", b.group(1)) if x.strip()
        ]
        s = s[: b.start()]
    w = re.search(
        r"^(.*)\bwith ([A-Z][\w. -]*(?:,\s*[A-Z][\w. -]*)*)\s*$", s
    )  # '... with ECG, CBC'
    if w and all(x.strip() in REPORTS for x in w.group(2).split(",")):
        bring += [x.strip() for x in w.group(2).split(",")]
        s = w.group(1)
    pod = re.search(r"\(POD (\d+)\)", s)
    if pod:
        s = s[: pod.start()] + s[pod.end() :]
    clinic = next((c for c in sorted(CLINICS, key=len, reverse=True) if c in s), "")
    if not clinic and "(Paediatrics)" in s:
        clinic = "Immunisation clinic (Paediatrics)"
        s = s.replace("(Paediatrics)", " ")
    if clinic:
        s = s.replace(clinic, " ")
    for _ in range(3):  # 'Review with reports in  on ' once clinic and date are gone
        s = re.sub(
            r"\s+(?:on|in|at)\s*(?=$|-|\.|\(|\s(?:on|in|at)\b)|^\s*(?:on|in|at)\s+|\(\s*\)",
            " ",
            s,
        )
        s = re.sub(r"\s+-\s+(?=-|$)|^\s*-\s+|\s-\s*$", " ", s)
    v_en, v_hi = _visit(s, review)
    c_en, c_hi = CLINICS.get(clinic, (clinic, clinic))
    if not clinic:
        review.append(f"follow-up place not found: {line}")
    d = date.fromisoformat(iso)
    long_en = f"{d.strftime('%A')}, {d.day} {d.strftime('%B')} {d.year}"
    long_hi = f"{HI_DAYS[d.weekday()]}, {d.day} {HI_MONTHS[d.month - 1]} {d.year}"
    en = f"{iso} ({long_en}): {c_en}. {v_en}."
    hi = f"{iso} ({long_hi}): {c_hi}। {v_hi}।"
    if pod:
        en += f" (Day {pod.group(1)} after the operation.)"
        hi += f" (ऑपरेशन के {pod.group(1)}वें दिन।)"
    if bring:
        rep = [REPORTS.get(x, (x, x)) for x in bring]
        for x in bring:
            if x not in REPORTS:
                review.append(f"report name not explained: {x}")
        en += " Bring: " + ", ".join(r[0] for r in rep) + "."
        hi += " साथ लाएँ: " + ", ".join(r[1] for r in rep) + "।"
    return en, hi, clinic, v_en


def _continue(line: str, review: list[str]) -> tuple[str, str]:
    found = [c for c in CONDITIONS if re.search(rf"\b{re.escape(c)}\b", line)]
    if not found:
        review.append(f"'continue previous medicines' line not explained: {line}")
        return line, line
    en = " and ".join(CONDITIONS[c][0] for c in found)
    hi = " और ".join(CONDITIONS[c][1] for c in found)
    return (
        f"Keep taking your other old medicines for {en} as before. They are not listed here.",
        f"{hi} की अपनी पुरानी दवाइयाँ पहले की तरह लेते रहें। वे यहाँ नहीं लिखी हैं।",
    )


def build(plan: H2Plan) -> Sheet:
    review = list(plan.unread)
    for m in plan.medicines:
        review += [f"{m.name}: {f}" for f in m.flags]
    en = [HEAD["title"][0], ""]
    hi = [HEAD["title"][1], ""]
    how: list[str] = []
    en += [HEAD["meds"][0]]
    hi += [HEAD["meds"][1]]
    for i, m in enumerate(plan.medicines, 1):
        sentence, b_en, b_hi = medicine_lines(m, review)
        how.append(sentence)
        en.append(f"{i}. {m.name} {_dose_en(m.dose)}".rstrip())
        hi.append(f"{i}. {m.name} {_dose_hi(m.dose)}".rstrip())
        en += [f"   - {b}" for b in b_en]
        hi += [f"   - {b}" for b in b_hi]
    for line in plan.continue_previous:
        c_en, c_hi = _continue(line, review)
        en.append(f"- {c_en}")
        hi.append(f"- {c_hi}")
    if plan.stops:
        en += ["", HEAD["stop"][0]]
        hi += ["", HEAD["stop"][1]]
        for name, why in plan.stops:
            r = STOP_REASONS.get(why)
            if r is None:
                review.append(f"stop reason not explained: {why}")
                r = (why, why)
            en.append(
                f"- STOP {name}. Do not take it any more"
                + (f": {r[0]}." if r[0] else ".")
            )
            hi.append(
                f"- {name} लेना बंद करें। इसे अब न लें" + (f": {r[1]}।" if r[1] else "।")
            )
    lists: dict[str, list[str]] = {}
    for key, head in [
        ("warning_signs", "warn"),
        ("diet", "diet"),
        ("activity", "activity"),
        ("wound_care", "wound_care"),
        ("other_advice", "other_advice"),
    ]:
        items = getattr(plan, key)
        if key == "other_advice":
            items = [x for x in items if x not in plan.continue_previous]
        pairs = [advice(x, review) for x in items]
        lists[key] = [p[0] for p in pairs]
        if pairs:
            en += ["", HEAD[head][0]] + [f"- {p[0]}" for p in pairs]
            hi += ["", HEAD[head][1]] + [f"- {p[1]}" for p in pairs]
    fus = []
    if plan.follow_ups:
        en += ["", HEAD["fu"][0]]
        hi += ["", HEAD["fu"][1]]
        for f in plan.follow_ups:
            l_en, l_hi, clinic, visit = follow_up(f.line, f.date, review)
            en.append(f"- {l_en}")
            hi.append(f"- {l_hi}")
            fus.append((clinic, visit))
    en += ["", HEAD["end"][0]]
    hi += ["", HEAD["end"][1]]
    return Sheet("\n".join(en) + "\n", "\n".join(hi) + "\n", how, lists, review)


def official(summary_id: str, plan: H2Plan) -> dict[str, Any]:
    """One line of submission/H2_predictions.jsonl (the evaluate.py format)."""
    sheet = build(plan)
    meds = []
    for m, how in zip(plan.medicines, sheet.how_to_take, strict=True):
        freq = m.freq_code or ""
        if m.slots and freq not in ("SOS", "WEEKLY"):
            freq = f"{freq} ({m.slots})".strip()
        when = _parts(" ; ".join([m.timing] + m.extras), [], m.name)
        meds.append(
            {
                "name": m.name,
                "dose": _dose_en(m.dose),
                "frequency": freq,
                "timing": ", ".join(e for k, e, _ in when if k == "when"),
                "duration": m.duration,
                "how_to_take_plain": how,
            }
        )
    fus = []
    for f in plan.follow_ups:
        _, _, clinic, visit = follow_up(f.line, f.date, [])
        fus.append(
            {
                "date": f.date,
                "with_whom": (clinic or f.with_whom)[:300],
                "purpose": visit[:300],
            }
        )
    return {
        "summary_id": summary_id,
        "care_plan": {
            "medicines": meds,
            "stop_medicines": [name for name, _ in plan.stops],
            "warning_signs": sheet.lists["warning_signs"],
            "diet": sheet.lists["diet"],
            "activity": sheet.lists["activity"],
            "follow_ups": fus,
            "wound_care": sheet.lists["wound_care"],
            "other_advice": sheet.lists["other_advice"],
            "continue_previous_medications": bool(plan.continue_previous),
        },
        "plain_text_en": sheet.en,
        "translation": {"language_code": "hi", "text": sheet.hi},
        "readability": {
            "metric": "flesch_kincaid_grade",
            "score": round(en_grade(sheet.en), 2),
        },
        "needs_review": sheet.review,
    }


ACTION = {
    "take": ("Take this medicine", "यह दवाई लें"),
    "sos": ("Take only when needed", "ज़रूरत होने पर ही लें"),
    "stop": ("Stop taking this medicine", "यह दवाई बंद कर दें"),
}


def medicine_fields(
    med: Med, review: list[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """The website's line for one medicine (action / what / how_much / when /
    how_long / note), English and Hindi, from the same tables as medicine_lines."""
    verb_en, verb_hi = _verb(med)
    parts = _parts(" ; ".join([med.timing] + med.extras), review, med.name)
    when_en = ", ".join(e for k, e, _ in parts if k == "when")
    when_hi = ", ".join(h for k, _, h in parts if k == "when")
    notes = [(e, h) for k, e, h in parts if k == "note"]
    if med.generic in PURPOSE:
        p_en, p_hi = PURPOSE[med.generic]
        notes.append(
            (f"What it is for: {p_en.rstrip('.')}", f"यह किसलिए है: {p_hi.rstrip('।')}")
        )
    how_long_en = how_long_hi = ""
    if med.taper:
        steps_en, steps_hi = [], []
        for dose, code, dur in med.taper:
            f_en, f_hi = FREQ.get(code, ("", ""))
            steps_en.append(f"{dose} {f_en} for {dur}".replace("  ", " "))
            day_hi = dur.replace("days", "दिन").replace("day", "दिन")
            steps_hi.append(f"{day_hi} तक {dose} {f_hi}".replace("  ", " "))
        much_en = f"{verb_en} " + ", then ".join(steps_en) + ", then stop"
        much_hi = ", फिर ".join(steps_hi) + f" {verb_hi}, फिर बंद कर दें"
        freq_en, freq_hi = when_en, when_hi
        action = "take"
    else:
        much_en = f"{verb_en} {_dose_en(med.dose)}".strip()
        much_hi = f"{_dose_hi(med.dose)} {verb_hi}".strip()
        if med.freq_code == "SOS":
            sos = next(
                ((e, h) for rx, e, h in SOS_FOR if re.fullmatch(rx, med.sos_for)), None
            )
            freq_en, freq_hi = sos or ("only when needed", "सिर्फ़ ज़रूरत पड़ने पर")
            action = "sos"
        else:
            freq_en, freq_hi = FREQ.get(med.freq_code or "", ("", ""))
            action = "take"
        s_en, s_hi = _slots(med.slots) if med.slots else ("", "")
        freq_en = f"{freq_en} {s_en}".strip()
        freq_hi = f"{freq_hi} {s_hi}".strip()
        if when_en:
            freq_en, freq_hi = f"{freq_en}, {when_en}", f"{freq_hi}, {when_hi}"
        how_long_en, how_long_hi = _duration(med.duration)
    # The time words also go in the note: the fridge sheet shows ticks, not "when".
    note_en = "; ".join(([when_en] if when_en else []) + [n[0] for n in notes])
    note_hi = "; ".join(([when_hi] if when_hi else []) + [n[1] for n in notes])
    en = {
        "action": ACTION[action][0],
        "what": med.name,
        "how_much": much_en,
        "when": freq_en.strip(", "),
        "how_long": how_long_en,
        "note": note_en,
    }
    hi = {
        "action": ACTION[action][1],
        "what": med.name,
        "how_much": much_hi,
        "when": freq_hi.strip(", "),
        "how_long": how_long_hi,
        "note": note_hi,
    }
    return en, hi


def stop_fields(name: str, why: str) -> tuple[dict[str, str], dict[str, str]]:
    r = STOP_REASONS.get(why) or (why, why)
    blank = {"how_much": "", "when": "", "how_long": ""}
    return (
        {"action": ACTION["stop"][0], "what": name, **blank, "note": r[0]},
        {"action": ACTION["stop"][1], "what": name, **blank, "note": r[1]},
    )
