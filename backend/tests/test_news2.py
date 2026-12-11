"""NEWS2 scoring (Royal College of Physicians, 2017)."""
from news2 import calculate_news2


def test_all_normal_scores_zero():
    r = calculate_news2(respiratory_rate=16, spo2=97, systolic_bp=120, heart_rate=75, temperature_c=37.0)
    assert r["score"] == 0 and r["risk"] == "LOW" and r["complete"]


def test_single_red_parameter_is_low_medium():
    r = calculate_news2(respiratory_rate=16, spo2=91, systolic_bp=120, heart_rate=75, temperature_c=37.0)
    assert r["breakdown"]["spo2"] == 3 and r["risk"] == "LOW_MEDIUM"


def test_high_risk():
    r = calculate_news2(respiratory_rate=26, spo2=90, systolic_bp=95, heart_rate=128, temperature_c=39.2, on_oxygen=True)
    assert r["score"] >= 7 and r["risk"] == "HIGH"


def test_band_edges():
    assert calculate_news2(heart_rate=90)["breakdown"]["heart_rate"] == 0
    assert calculate_news2(heart_rate=91)["breakdown"]["heart_rate"] == 1
    assert calculate_news2(heart_rate=131)["breakdown"]["heart_rate"] == 3
    assert calculate_news2(temperature_c=38.0)["breakdown"]["temperature_c"] == 0
    assert calculate_news2(temperature_c=39.1)["breakdown"]["temperature_c"] == 2


def test_missing_values_marked_partial():
    r = calculate_news2(spo2=97, heart_rate=75, temperature_c=37.0)
    assert not r["complete"] and set(r["missing_parameters"]) == {"respiratory_rate", "systolic_bp"}


def test_consciousness_not_alert_scores_three():
    assert calculate_news2(alert=False)["breakdown"]["consciousness"] == 3
