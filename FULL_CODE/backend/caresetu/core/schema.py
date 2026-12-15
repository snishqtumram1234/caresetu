"""Care plan schema: what every later stage reads and writes.

ASSUMPTION: evaluate.py is not released. Field names follow docs/spec.pdf and are
not confirmed against the official format.

Unstated in the source means None. Unknown field names are rejected, so a
misspelled key cannot silently turn into None.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class MedAction(StrEnum):
    START = "START"
    CONTINUE = "CONTINUE"
    STOP = "STOP"
    HOLD = "HOLD"
    PRN_SOS = "PRN_SOS"
    IN_HOSPITAL_ONLY = "IN_HOSPITAL_ONLY"


class Frequency(StrEnum):
    OD = "OD"
    BD = "BD"
    TDS = "TDS"
    QID = "QID"
    HS = "HS"
    SOS = "SOS"


class Subject(StrEnum):
    PATIENT = "PATIENT"
    MOTHER = "MOTHER"
    BABY = "BABY"


class Category(StrEnum):
    DIET = "DIET"
    ACTIVITY = "ACTIVITY"
    OTHER = "OTHER"


class Polarity(StrEnum):
    DO = "DO"
    AVOID = "AVOID"


class Ingredient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generic: str
    strength: str | None = None


class TaperPhase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: str
    dose: str
    frequency_code: Frequency | None = None


class Medicine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    raw_quote: str
    drug_name_source: str
    ingredients: list[Ingredient] = Field(default_factory=list)
    dose_quantity: str | None = None
    dose_form: str | None = None
    route: str | None = None
    # A frequency with no code (e.g. alternate days) stays in frequency_text only.
    frequency_code: Frequency | None = None
    frequency_text: str | None = None
    timing: str | None = None
    duration_days: int | None = Field(default=None, strict=True, ge=0)
    duration_text: str | None = None
    med_action: MedAction
    taper_phases: list[TaperPhase] = Field(default_factory=list)
    conditional_note: str | None = None
    patient_subject: Subject


class WarningSign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    raw_quote: str
    trigger_condition: str
    action: str | None = None


class DietActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    raw_quote: str
    category: Category
    polarity: Polarity
    instruction: str
    numeric_limit: str | None = None


class FollowUp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    raw_quote: str
    when_text: str | None = None
    # Text, not a date: copied as written, never "fixed".
    calendar_date: str | None = None
    department_or_test: str | None = None


class CarePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Required: an empty list means "none", a missing list is an error.
    medicines: list[Medicine]
    warning_signs: list[WarningSign]
    diet_activity: list[DietActivity]
    follow_ups: list[FollowUp]
