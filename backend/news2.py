"""
NEWS2 (National Early Warning Score 2) — Royal College of Physicians, 2017.

Used as a validated clinical baseline next to the Random Forest model, so the
dashboard and the paper can show how the ML prediction compares with the
standard hospital early-warning score.

Only parameters that were actually measured are scored. If any parameter is
missing, the result is marked incomplete (`complete: False`) and lists what
was missing, so a partial score is never presented as a full NEWS2.

Assumptions (the hardware cannot measure these):
  - patient is breathing room air (no supplemental O2)  -> 0 points
  - consciousness is "Alert"                             -> 0 points
"""
from typing import Optional


def _band(value: float, bands) -> int:
    for upper, points in bands:
        if value <= upper:
            return points
    return bands[-1][1]


# (inclusive upper bound, points)
RR_BANDS   = [(8, 3), (11, 1), (20, 0), (24, 2), (float("inf"), 3)]
SPO2_BANDS = [(91, 3), (93, 2), (95, 1), (float("inf"), 0)]           # Scale 1
SBP_BANDS  = [(90, 3), (100, 2), (110, 1), (219, 0), (float("inf"), 3)]
HR_BANDS   = [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2), (float("inf"), 3)]
TEMP_C_BANDS = [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1), (float("inf"), 2)]


def f_to_c(temp_f: Optional[float]) -> Optional[float]:
    if temp_f is None:
        return None
    return (float(temp_f) - 32.0) * 5.0 / 9.0


def calculate_news2(
    respiratory_rate: Optional[float] = None,
    spo2: Optional[float] = None,
    systolic_bp: Optional[float] = None,
    heart_rate: Optional[float] = None,
    temperature_c: Optional[float] = None,
    on_oxygen: bool = False,
    alert: bool = True,
) -> dict:
    params = {
        "respiratory_rate": (respiratory_rate, RR_BANDS),
        "spo2":             (spo2, SPO2_BANDS),
        "systolic_bp":      (systolic_bp, SBP_BANDS),
        "heart_rate":       (heart_rate, HR_BANDS),
        "temperature_c":    (round(temperature_c, 1) if temperature_c is not None else None, TEMP_C_BANDS),
    }

    breakdown, missing = {}, []
    for name, (value, bands) in params.items():
        if value is None:
            missing.append(name)
            continue
        breakdown[name] = _band(float(value), bands)

    breakdown["supplemental_oxygen"] = 2 if on_oxygen else 0
    breakdown["consciousness"] = 0 if alert else 3

    score = sum(breakdown.values())
    any_red = any(p == 3 for p in breakdown.values())

    if score >= 7:
        risk, response = "HIGH", "Emergency response — continuous monitoring, critical care team"
    elif score >= 5:
        risk, response = "MEDIUM", "Urgent response — clinician review within 1 hour"
    elif any_red:
        risk, response = "LOW_MEDIUM", "Urgent ward-based review (single parameter scored 3)"
    else:
        risk, response = "LOW", "Routine monitoring"

    return {
        "score": score,
        "risk": risk,
        "clinical_response": response,
        "breakdown": breakdown,
        "complete": not missing,
        "missing_parameters": missing,
    }


# NEWS2 risk -> VitaGuard risk vocabulary (used for side-by-side display)
NEWS2_TO_VITAGUARD = {
    "LOW": "LOW",
    "LOW_MEDIUM": "HIGH",
    "MEDIUM": "HIGH",
    "HIGH": "CRITICAL",
}
