"""FHIR adapter tests. All bundles are synthetic."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app import fhir, main

AS_OF = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
MAX_AGE = dict.fromkeys([*fhir._INPUTS, "confusion"], HOUR)
CODES = {
    "resp_rate": ("9279-1", "/min"),
    "sbp": ("8480-6", "mm[Hg]"),
    "dbp": ("8462-4", "mm[Hg]"),
    "gcs": ("9269-2", "{score}"),
    "weight_kg": ("29463-7", "kg"),
    "height_cm": ("8302-2", "cm"),
}


def coded(code):
    return {"coding": [{"system": "http://loinc.org", "code": code}]}


def qty(value, unit):
    return {"value": value, "system": "http://unitsofmeasure.org", "code": unit}


def obs(code, value, unit, minutes_ago=10, **extra):
    return {
        "resourceType": "Observation",
        "id": f"{code}-{minutes_ago}",
        "status": "final",
        "code": coded(code),
        "subject": {"reference": "Patient/synthetic"},
        "effectiveDateTime": (AS_OF - timedelta(minutes=minutes_ago)).isoformat(),
        "valueQuantity": qty(value, unit),
        **extra,
    }


def vital(name, value, minutes_ago=10, **extra):
    code, unit = CODES[name]
    return obs(code, value, unit, minutes_ago, **extra)


def bundle(*resources, **extra):
    return {"resourceType": "Bundle", "type": "collection", "entry": [{"resource": r} for r in resources], **extra}


def patient(born="1950-01-10", id="synthetic"):
    return {"resourceType": "Patient", "id": id, "birthDate": born}


def qsofa(*resources, as_of=AS_OF, max_age=MAX_AGE, **extra):
    return fhir.qsofa_from_bundle(bundle(*resources, **extra), as_of=as_of, max_age=max_age)


def rest():
    """Normal systolic BP and GCS, so a test can vary respiratory rate alone."""
    return [vital("sbp", 120), vital("gcs", 15)]


def missing(out):
    assert (out["status"] == "incomplete") is bool(out["missing"])
    assert (out["result"] is None) is bool(out["missing"])
    return {m["input"]: m["reason"] for m in out["missing"]}


def curb_resources(urea, *, born="1950-01-10"):
    panel = obs("85354-9", 0, "")
    del panel["valueQuantity"]
    panel["component"] = [
        {"code": coded("8480-6"), "valueQuantity": qty(120, "mm[Hg]")},
        {"code": coded("8462-4"), "valueQuantity": qty(80, "mm[Hg]")},
    ]
    return [patient(born), panel, vital("resp_rate", 18), urea]


def curb(urea, *, born="1950-01-10", confusion=fhir.Reading(False, AS_OF, "clinician entry")):
    resources = curb_resources(urea, born=born)
    return fhir.curb65_from_bundle(bundle(*resources), as_of=AS_OF, max_age=MAX_AGE, confusion=confusion)


# --- complete scores ---------------------------------------------------------


@pytest.mark.parametrize(
    "rr, sbp, gcs, score", [(21, 101, 15, 0), (22, 101, 15, 1), (21, 100, 15, 1), (21, 101, 14, 1), (22, 100, 14, 3)]
)
def test_qsofa_band_edges(rr, sbp, gcs, score):
    out = qsofa(vital("resp_rate", rr), vital("sbp", sbp), vital("gcs", gcs))
    assert out["status"] == "complete" and out["result"]["score"] == score


def test_every_input_carries_time_and_source_and_output_is_json():
    out = qsofa(vital("resp_rate", 18), *rest())
    assert out["inputs"]["resp_rate"] == {
        "value": 18.0,
        "observed_at": "2026-01-10T11:50:00+00:00",
        "source": "Observation/9279-1-10",
        "original": {"value": 18.0, "unit": "/min", "loinc": "9279-1"},
    }
    json.dumps(out)


def test_curb65_reads_bp_panel_age_and_urea():
    out = curb(obs("22664-7", 7.1, "mmol/L"))
    assert out["status"] == "complete" and out["result"]["score"] == 2  # urea and age
    assert out["inputs"]["age"]["value"] == 76


@pytest.mark.parametrize("born, age, point", [("1961-01-10", 65, True), ("1961-01-11", 64, False)])
def test_age_turns_65_on_the_birthday(born, age, point):
    out = curb(obs("22664-7", 5, "mmol/L"), born=born)
    assert out["inputs"]["age"]["value"] == age
    assert out["result"]["criteria"]["age_65_or_more"] is point


# --- units -------------------------------------------------------------------


@pytest.mark.parametrize(
    "code, value, unit, mmol, point",
    [
        ("22664-7", 7, "mmol/L", 7.0, False),
        ("14937-7", 7.1, "mmol/L", 7.1, True),
        ("3094-0", 28.014, "mg/dL", 10.0, True),
        ("3091-6", 60.056, "mg/dL", 10.0, True),
        # Same number and unit, different analyte, different CURB-65 point.
        ("3094-0", 30, "mg/dL", 10.709, True),
        ("3091-6", 30, "mg/dL", 4.995, False),
    ],
)
def test_urea_and_urea_nitrogen_are_not_interchangeable(code, value, unit, mmol, point):
    out = curb(obs(code, value, unit))
    assert out["inputs"]["urea_mmol_l"]["value"] == pytest.approx(mmol, abs=0.001)
    assert out["result"]["criteria"]["urea_over_7"] is point


# 7 mmol/L is 7 x 6.0056 = 42.0392 mg/dL of urea, or 7 x 2.8014 = 19.6098 mg/dL of urea nitrogen.
@pytest.mark.parametrize("number", [float, Decimal])
@pytest.mark.parametrize(
    "code, value, point",
    [("3091-6", "42.0392", False), ("3091-6", "42.0393", True), ("3094-0", "19.6098", False), ("3094-0", "19.6099", True)],
)
def test_converted_urea_of_exactly_7_scores_no_point(code, value, point, number):
    out = curb(obs(code, number(value), "mg/dL"))
    assert (out["inputs"]["urea_mmol_l"]["value"] == 7) is not point
    assert out["result"]["criteria"]["urea_over_7"] is point


@pytest.mark.parametrize("value", ["7.0000000000000001", "6.9999999999999999999"])
def test_digits_that_a_float_would_drop_are_refused_not_rounded_onto_the_cut_off(value):
    assert float(value) == 7
    out = curb(obs("22664-7", Decimal(value), "mmol/L"))
    assert missing(out) == {"urea_mmol_l": "unusable"}
    assert [i["reason"] for i in out["issues"]] == ["too_many_digits"]


@pytest.mark.parametrize("value, point", [("7", False), ("7.000", False), ("7.1", True), ("7.000000000000001", True)])
def test_decimal_that_a_float_can_hold_is_scored(value, point):
    out = curb(obs("22664-7", Decimal(value), "mmol/L"))
    assert out["result"]["criteria"]["urea_over_7"] is point


@pytest.mark.parametrize(
    "weight, w_unit, height, h_unit",
    [(70, "kg", 170, "cm"), (70000, "g", 1.7, "m"), (154.3236, "[lb_av]", 66.92913, "[in_i]")],
)
def test_bmi_unit_conversion(weight, w_unit, height, h_unit):
    resources = obs("29463-7", weight, w_unit), obs("8302-2", height, h_unit)
    out = fhir.bmi_from_bundle(bundle(*resources), as_of=AS_OF, max_age=MAX_AGE)
    assert out["result"]["bmi"] == 24.2


# IUPAC conventional atomic weights, so the factors are not copied from the code.
C, H, N, O = 12.011, 1.008, 14.007, 15.999


@pytest.mark.parametrize("code, molar_mass", [("3094-0", 2 * N), ("3091-6", C + 4 * H + 2 * N + O)])
def test_urea_factors_follow_from_the_molar_masses(code, molar_mass):
    value = curb(obs(code, 100, "mg/dL"))["inputs"]["urea_mmol_l"]["value"]
    assert value == pytest.approx(1000 / molar_mass, rel=1e-9)  # 100 mg/dL is 1000 mg/L


@pytest.mark.parametrize("value, unit, kg", [(100, "[lb_av]", 45.359237), (70250, "g", 70.25)])
def test_pound_and_gram_are_exactly_their_definitions(value, unit, kg):
    b = bundle(obs("29463-7", value, unit), vital("height_cm", 170))
    out = fhir.bmi_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    assert out["inputs"]["weight_kg"]["value"] == kg


def test_other_documented_ucum_spellings_mean_the_same():
    out = qsofa(obs("9279-1", 22, "{breaths}/min"), vital("sbp", 120), obs("9269-2", 14, "1"))
    assert (out["inputs"]["resp_rate"]["value"], out["inputs"]["gcs"]["value"]) == (22, 14)


def test_pressures_are_taken_from_the_panel_unchanged():
    out = curb(obs("22664-7", 5, "mmol/L"))
    assert (out["inputs"]["sbp"]["value"], out["inputs"]["dbp"]["value"]) == (120, 80)


def test_decimal_values_are_accepted():
    assert qsofa(vital("resp_rate", Decimal("22.0")), *rest())["result"]["score"] == 1


# --- missing, stale and unusable data never become a score --------------------


@pytest.mark.parametrize("absent", ["resp_rate", "sbp", "gcs"])
def test_missing_input_is_incomplete_even_if_already_positive(absent):
    values = {"resp_rate": 30, "sbp": 80, "gcs": 9}
    out = qsofa(*[vital(n, v) for n, v in values.items() if n != absent])
    assert missing(out) == {absent: "not_found"}


def test_freshness_limit_is_inclusive():
    assert missing(qsofa(vital("resp_rate", 18, 60), *rest())) == {}
    assert missing(qsofa(vital("resp_rate", 18, 61), *rest())) == {"resp_rate": "stale"}


def test_freshness_compares_instants_across_offsets():
    late = vital("resp_rate", 18, effectiveDateTime="2026-01-10T17:20:00+05:30")  # 11:50Z
    assert missing(qsofa(late, *rest())) == {}


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"status": "entered-in-error"}, "status_not_final"),
        ({"status": "preliminary"}, "status_not_final"),
        ({"subject": None}, "no_subject"),
        ({"subject": {"reference": ""}}, "no_subject"),
        ({"subject": {"reference": 5}}, "no_subject"),
        ({"subject": {"reference": "#p"}}, "unsupported_subject"),
        ({"subject": {"reference": "Group/1"}}, "unsupported_subject"),
        ({"subject": {"reference": "https://a.example/fhir/Group/1"}}, "unsupported_subject"),
        ({"subject": {"reference": "Patient/synthetic", "type": "Group"}}, "unsupported_subject"),
        ({"subject": {"reference": "https://a.example/fhir/Observation/1#/Patient/p"}}, "unsupported_subject"),
        ({"focus": [{"reference": "Patient/fetus"}]}, "unsupported_focus"),
        ({"modifierExtension": [{"url": "http://example.org/negated"}]}, "unknown_modifier_extension"),
        ({"effectiveDateTime": "2026-01-10"}, "no_exact_observation_time"),
        ({"effectiveDateTime": "2026-01-10T11:50:00"}, "no_exact_observation_time"),
        ({"effectiveDateTime": None}, "no_exact_observation_time"),
        ({"effectiveDateTime": "2026-01-10T12:00:01Z"}, "observed_after_as_of"),
        ({"issued": "2026-01-10T12:00:01Z"}, "issued_after_as_of"),
        ({"issued": "yesterday"}, "invalid_issued_time"),
        ({"issued": "2026-01-10T11:49:59Z"}, "issued_before_observed"),
        ({"effectiveDateTime": "2026-01-10T12:05:00Z", "issued": "2026-01-10T11:50:00Z"}, "issued_before_observed"),
        ({"valueQuantity": None}, "no_value"),
        ({"dataAbsentReason": {"text": "refused"}}, "no_value"),
        ({"valueQuantity": qty(True, "/min")}, "no_value"),
        ({"valueQuantity": qty("18", "/min")}, "no_value"),
        ({"valueQuantity": {**qty(18, "/min"), "comparator": ">"}}, "inexact_value"),
        ({"valueQuantity": qty(18, "/s")}, "unsupported_unit"),
        ({"valueQuantity": {"value": 18, "unit": "/min"}}, "unsupported_unit"),
        ({"valueQuantity": {"value": 18, "code": "/min"}}, "unsupported_unit"),
        ({"valueQuantity": {**qty(18, "/min"), "system": "http://example.org"}}, "unsupported_unit"),
        ({"valueQuantity": qty(18, ["/min"])}, "unsupported_unit"),
        ({"valueQuantity": qty(float("nan"), "/min")}, "out_of_range"),
        ({"valueQuantity": qty(float("inf"), "/min")}, "out_of_range"),
        ({"valueQuantity": qty(-1, "/min")}, "out_of_range"),
        ({"valueQuantity": qty(10**400, "/min")}, "out_of_range"),
        ({"valueQuantity": qty(Decimal("NaN"), "/min")}, "out_of_range"),
        ({"valueQuantity": qty(Decimal("Infinity"), "/min")}, "out_of_range"),
        ({"valueQuantity": qty(Decimal("21.99999999999999999"), "/min")}, "too_many_digits"),  # 22.0 as a float
        ({"valueQuantity": qty(Decimal("1e-999999999"), "/min")}, "too_many_digits"),  # must not hang
    ],
)
def test_unusable_observation_is_reported_not_scored(change, reason):
    out = qsofa(vital("resp_rate", 18, **change), *rest())
    assert missing(out) == {"resp_rate": "unusable"}
    (issue,) = out["issues"]
    assert (issue["input"], issue["source"], issue["reason"]) == ("resp_rate", "Observation/9279-1-10", reason)


@pytest.mark.parametrize("gcs", [2, 16, 14.5])
def test_impossible_gcs_is_rejected(gcs):
    assert missing(qsofa(vital("resp_rate", 18), vital("sbp", 120), vital("gcs", gcs))) == {"gcs": "unusable"}


def test_lowest_and_highest_gcs_are_scored():
    for gcs, score in ((3, 1), (15, 0)):
        assert qsofa(vital("resp_rate", 18), vital("sbp", 120), vital("gcs", gcs))["result"]["score"] == score


@pytest.mark.parametrize("weight, expected", [(0, {"weight_kg": "unusable"}), (-0.5, {"weight_kg": "unusable"}), (0.5, {})])
def test_weight_must_be_above_zero(weight, expected):
    b = bundle(vital("weight_kg", weight), vital("height_cm", 170))
    assert missing(fhir.bmi_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)) == expected


def test_zero_respiratory_rate_is_a_measurement():
    assert qsofa(vital("resp_rate", 0), *rest())["inputs"]["resp_rate"]["value"] == 0


@pytest.mark.parametrize("status", ["final", "amended", "corrected"])
def test_final_and_corrected_results_are_used(status):
    assert missing(qsofa(vital("resp_rate", 18, status=status), *rest())) == {}


def test_weight_and_height_of_two_different_people_in_one_record_are_not_combined():
    people = [vital(n, v, focus=[{"reference": f"Patient/{p}"}]) for n, v, p in (("weight_kg", 70, "a"), ("height_cm", 170, "b"))]
    out = fhir.bmi_from_bundle(bundle(*people), as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out) == {"weight_kg": "unusable", "height_cm": "unusable"}


def test_reading_observed_and_issued_exactly_at_as_of_is_used():
    assert missing(qsofa(vital("resp_rate", 18, 0, issued=AS_OF.isoformat()), *rest())) == {}


@pytest.mark.parametrize("field", ["effectiveDateTime", "issued"])
@pytest.mark.parametrize(
    "time, known",
    [
        ("12:00:00.000000", True),
        ("12:00:00.0000000", True),  # .NET writes seven digits
        ("11:59:59.9999999", True),
        ("12:00:00.0000001", False),
        ("12:00:00.000000000900", False),
    ],
)
def test_time_finer_than_a_microsecond_is_not_rounded_down_to_as_of(field, time, known):
    out = qsofa(vital("resp_rate", 24, **{field: f"2026-01-10T{time}Z"}), *rest())
    assert missing(out) == ({} if known else {"resp_rate": "unusable"})


def test_time_finer_than_a_microsecond_is_reported_rounded_up():
    out = qsofa(vital("resp_rate", 18, effectiveDateTime="2026-01-10T11:50:00.1234561Z"), *rest())
    assert out["inputs"]["resp_rate"]["observed_at"] == "2026-01-10T11:50:00.123457+00:00"


@pytest.mark.parametrize(
    "observed, issued, usable",
    [
        ("0000009", "0000001", False),
        ("0000001", "0000009", True),
        ("0000001", "000000100", True),  # the same time, written with more digits
        ("0000001", "000000", False),
    ],
)
def test_issued_before_observed_is_noticed_below_a_microsecond(observed, issued, usable):
    at = "2026-01-10T11:50:00."
    out = qsofa(vital("resp_rate", 18, effectiveDateTime=f"{at}{observed}Z", issued=f"{at}{issued}Z"), *rest())
    assert missing(out) == ({} if usable else {"resp_rate": "unusable"})
    assert [i["reason"] for i in out["issues"]] == ([] if usable else ["issued_before_observed"])


def test_newest_reading_is_found_below_a_microsecond_in_any_order():
    readings = [vital("resp_rate", v, effectiveDateTime=f"2026-01-10T11:50:00.{t}Z") for v, t in ((18, "0000001"), (24, "0000009"))]
    for pair in (readings, readings[::-1]):
        assert qsofa(*pair, *rest())["inputs"]["resp_rate"]["value"] == 24


@pytest.mark.parametrize("skipped_at, reason", [("0000009", "newer_reading_unusable"), ("0000005", None), ("0000001", None)])
def test_skipped_reading_newer_by_less_than_a_microsecond_is_noticed(skipped_at, reason):
    used = vital("resp_rate", 18, effectiveDateTime="2026-01-10T11:50:00.0000005Z")
    # An unknown unit, so the values cannot be compared and only the time can stop the score.
    skipped = obs("9279-1", 40, "/h", effectiveDateTime=f"2026-01-10T11:50:00.{skipped_at}Z")
    assert missing(qsofa(used, skipped, *rest())) == ({"resp_rate": reason} if reason else {})


@pytest.mark.parametrize("time, reason", [("11:00:00", None), ("11:00:00.0000001", None), ("10:59:59.9999999", "stale")])
def test_freshness_limit_is_exact_below_a_microsecond(time, reason):
    out = qsofa(vital("resp_rate", 18, effectiveDateTime=f"2026-01-10T{time}Z"), *rest())
    assert missing(out) == ({"resp_rate": reason} if reason else {})


@pytest.mark.parametrize("fold, observed", [(0, "00:30:00"), (1, "01:30:00")])
def test_time_just_after_as_of_is_unknown_in_the_hour_that_repeats(fold, observed):
    # 01:30 happens twice in London on 25 October 2026.
    as_of = datetime(2026, 10, 25, 1, 30, tzinfo=ZoneInfo("Europe/London"), fold=fold)
    for digits, known in (("0000000", True), ("0000001", False)):
        time = f"2026-10-25T{observed}.{digits}Z"
        resources = [{**r, "effectiveDateTime": time} for r in (vital("resp_rate", 18), *rest())]
        assert (qsofa(*resources, as_of=as_of)["status"] == "complete") is known


def test_time_that_rounds_up_past_the_last_representable_one_is_skipped():
    late = vital("resp_rate", 24, effectiveDateTime="9999-12-31T23:59:59.9999999Z")
    assert missing(qsofa(late, *rest())) == {"resp_rate": "unusable"}


def test_reading_issued_at_the_moment_it_was_observed_is_used():
    # The same instant, written with another offset.
    assert missing(qsofa(vital("resp_rate", 18, issued="2026-01-10T13:50:00+02:00"), *rest())) == {}


def test_effective_instant_is_an_observation_time():
    instant = vital("resp_rate", 18, effectiveInstant="2026-01-10T11:50:00Z")
    del instant["effectiveDateTime"]
    assert missing(qsofa(instant, *rest())) == {}


@pytest.mark.parametrize("on_component", [False, True])
def test_modifier_extension_on_a_panel_or_its_component_is_respected(on_component):
    panel = obs("85354-9", 0, "")
    del panel["valueQuantity"]
    panel["component"] = [{"code": coded("8480-6"), "valueQuantity": qty(120, "mm[Hg]")}]
    (panel["component"][0] if on_component else panel)["modifierExtension"] = [{"url": "http://example.org/negated"}]
    out = qsofa(vital("resp_rate", 18), panel, vital("gcs", 15))
    assert missing(out) == {"sbp": "unusable"}
    assert [i["reason"] for i in out["issues"]] == ["unknown_modifier_extension"]


def test_issues_with_inputs_of_other_scores_are_left_out():
    b = bundle(vital("weight_kg", 70), vital("height_cm", 170), vital("resp_rate", 18, status="preliminary"))
    assert fhir.bmi_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)["issues"] == []


def test_malformed_parts_are_skipped_without_hiding_the_rest():
    odd_code = {"coding": [None, {"system": "http://loinc.org", "code": ["9279-1"]}, *coded("9279-1")["coding"]]}
    b = bundle(vital("resp_rate", 18) | {"code": odd_code}, *rest())
    b["entry"] += [None, {}, {"resource": None}]
    assert missing(fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)) == {}


def test_non_loinc_code_is_not_matched():
    other = vital("resp_rate", 18) | {"code": {"coding": [{"system": "http://example.org", "code": "9279-1"}]}}
    assert missing(qsofa(other, *rest())) == {"resp_rate": "not_found"}


def test_result_coded_as_both_urea_and_urea_nitrogen_is_rejected():
    both = {"coding": coded("3094-0")["coding"] + coded("3091-6")["coding"]}
    out = curb(obs("3094-0", 30, "mg/dL") | {"code": both})
    assert missing(out) == {"urea_mmol_l": "unusable"}
    assert [i["reason"] for i in out["issues"]] == ["ambiguous_code"]


# --- choosing between readings -----------------------------------------------


def test_latest_usable_reading_wins_in_any_order():
    readings = [vital("resp_rate", 30, 50), vital("resp_rate", 18, 5), vital("resp_rate", 28, 20)]
    for order in (readings, readings[::-1]):
        assert qsofa(*order, *rest())["inputs"]["resp_rate"]["value"] == 18


@pytest.mark.parametrize("status", ["entered-in-error", "cancelled"])
@pytest.mark.parametrize("time", [{}, {"effectiveDateTime": None}])
def test_withdrawn_newer_reading_is_disclosed_and_the_older_one_is_used(status, time):
    out = qsofa(vital("resp_rate", 24, 20), vital("resp_rate", 18, 5, status=status, **time), *rest())
    assert out["inputs"]["resp_rate"]["value"] == 24
    assert out["issues"][0]["source"] == "Observation/9279-1-5"


NEWER = "newer_reading_unusable"
UNKNOWN = "skipped_reading_time_unknown"
UNUSABLE = [
    {"valueQuantity": {**qty(30, "/min"), "comparator": ">"}},
    {"valueQuantity": qty(30, "/s")},
    {"valueQuantity": None},
    {"valueQuantity": qty(300, "/min")},
    {"status": "preliminary"},
    {"status": "registered"},
    {"status": "unknown"},
    {"status": None},
    {"subject": None},
    {"focus": [{"reference": "Device/1"}]},
    {"modifierExtension": [{"url": "http://example.org/unknown"}]},
    {"issued": "yesterday"},
]


@pytest.mark.parametrize("change", UNUSABLE)
def test_older_reading_does_not_replace_a_newer_unusable_one(change):
    older = vital("resp_rate", 18, 20)
    for order in ([older, vital("resp_rate", 30, 5, **change)], [vital("resp_rate", 30, 5, **change), older]):
        out = qsofa(*order, *rest())
        assert missing(out) == {"resp_rate": NEWER}
        assert out["issues"][0]["observed_at"] == "2026-01-10T11:55:00+00:00"


@pytest.mark.parametrize("change", UNUSABLE)
@pytest.mark.parametrize("minutes_ago", [21, -1])
def test_unusable_reading_that_is_older_or_not_yet_known_is_only_listed(change, minutes_ago):
    out = qsofa(vital("resp_rate", 18, 20), vital("resp_rate", 30, minutes_ago, **change), *rest())
    assert missing(out) == {} and len(out["issues"]) == 1


def test_unusable_reading_blocks_from_the_moment_it_is_known():
    def out(minutes_ago, issued):
        late = vital("resp_rate", 30, minutes_ago, status="preliminary", issued=issued)
        return missing(qsofa(vital("resp_rate", 18, 20), late, *rest()))

    assert out(0, None) == {"resp_rate": NEWER}
    assert out(5, "2026-01-10T12:00:00Z") == {"resp_rate": NEWER}
    assert out(5, "2026-01-10T12:00:01Z") == {}
    assert out(5, "2026-01-10T11:00:00Z") == {"resp_rate": NEWER}  # issued too early to be true
    # Dated after as_of, but already issued by then, so it was known.
    assert out(-5, "2026-01-10T12:00:00Z") == {"resp_rate": NEWER}
    assert out(-5, "2026-01-10T12:00:01Z") == {}


@pytest.mark.parametrize("minutes_ago", [5, -5])
def test_final_reading_issued_before_it_was_observed_does_not_leave_the_older_one_in_use(minutes_ago):
    wrong = vital("weight_kg", 90, minutes_ago, issued="2026-01-10T11:00:00Z")
    resources = vital("height_cm", 170), vital("weight_kg", 70, 20), wrong
    out = fhir.bmi_from_bundle(bundle(*resources), as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out) == {"weight_kg": NEWER}
    assert [i["reason"] for i in out["issues"]] == ["issued_before_observed"]


# The usable reading is from 11:40Z on 10 January.
@pytest.mark.parametrize(
    "time, reason",
    [
        ({}, UNKNOWN),
        ({"effectiveDateTime": "soon"}, UNKNOWN),
        ({"effectiveDateTime": 5}, UNKNOWN),
        ({"effectiveDateTime": "2026"}, UNKNOWN),
        ({"effectiveDateTime": "0001-01-01"}, UNKNOWN),  # no earlier moment can be represented
        ({"effectiveDateTime": "2026-01-10"}, UNKNOWN),
        ({"effectiveDateTime": "2026-01-10T11:55:00"}, UNKNOWN),
        ({"effectiveDateTime": "2026-01-09"}, UNKNOWN),  # ends at 12:00Z on the 10th at UTC-12
        ({"effectiveDateTime": "2026-01-08"}, None),
        ({"effectiveDateTime": "2026-01-08T11:55:00"}, None),
        ({"effectiveDateTime": "2026-01-11"}, UNKNOWN),  # began at 10:00Z on the 10th at UTC+14
        ({"effectiveDateTime": "2026-01-12"}, None),  # after as_of everywhere
        # Issued by 11:40Z means observed by then.
        ({"issued": "2026-01-10T11:40:00Z"}, None),
        ({"issued": "2026-01-10T11:40:01Z"}, UNKNOWN),
        ({"effectiveDateTime": "2026-01-10", "issued": "2026-01-10T11:40:00Z"}, None),
        ({"effectiveDateTime": "2026-01-08", "issued": "2026-01-10T11:50:00Z"}, None),
        ({"issued": "2026-01-10T12:00:01Z"}, None),  # not known at as_of
        ({"effectivePeriod": {"start": "2026-01-10T11:00:00Z", "end": "2026-01-10T11:55:00Z"}}, NEWER),
        ({"effectivePeriod": {"start": "2026-01-10T11:00:00Z", "end": "2026-01-10T11:40:00Z"}}, None),
        ({"effectivePeriod": {"start": "2026-01-10T11:00:00Z"}}, UNKNOWN),
    ],
)
def test_skipped_reading_without_an_exact_time(time, reason):
    skipped = vital("resp_rate", 30)
    del skipped["effectiveDateTime"]
    out = qsofa(vital("resp_rate", 18, 20), skipped | time, *rest())
    assert missing(out) == ({"resp_rate": reason} if reason else {})
    assert [i["reason"] for i in out["issues"]] == ["no_exact_observation_time"]
    assert (out["issues"][0]["observed_at"] is None) is ("effectivePeriod" not in time or reason == UNKNOWN)


@pytest.mark.parametrize(
    "day, used_at, as_of, reason",
    [
        ("2026-01-09", "2026-01-10T11:59:59Z", "2026-01-10T12:30:00Z", UNKNOWN),  # ends at 12:00Z on the 10th
        ("2026-01-09", "2026-01-10T12:00:00Z", "2026-01-10T12:30:00Z", None),
        ("2026-01-11", "2026-01-10T10:00:00Z", "2026-01-10T10:00:00Z", UNKNOWN),  # begins at 10:00Z on the 10th
        ("2026-01-11", "2026-01-10T09:50:00Z", "2026-01-10T10:00:00Z", NEWER),  # all of that day is later
        ("2026-01-11", "2026-01-10T09:50:00Z", "2026-01-10T09:59:59Z", None),  # not begun anywhere at as_of
    ],
)
def test_date_limits_are_the_furthest_time_zones(day, used_at, as_of, reason):
    used = [r | {"effectiveDateTime": used_at} for r in (vital("resp_rate", 18), *rest())]
    skipped = vital("resp_rate", 30, effectiveDateTime=day)
    out = qsofa(*used, skipped, as_of=datetime.fromisoformat(as_of))
    assert missing(out) == ({"resp_rate": reason} if reason else {})


def test_newer_unusable_reading_is_noticed_by_its_effective_instant():
    newer = vital("resp_rate", 30, status="preliminary", effectiveInstant="2026-01-10T11:55:00Z")
    del newer["effectiveDateTime"]
    assert missing(qsofa(vital("resp_rate", 18, 20), newer, *rest())) == {"resp_rate": NEWER}


def test_known_newer_reading_is_reported_before_one_of_unknown_time():
    undated = vital("resp_rate", 30, effectiveDateTime=None)
    newer = vital("resp_rate", 30, 5, status="preliminary")
    for order in ([undated, newer], [newer, undated]):
        assert missing(qsofa(vital("resp_rate", 18, 20), *order, *rest())) == {"resp_rate": NEWER}


def test_stale_and_conflicting_keep_their_own_reason():
    newer = vital("resp_rate", 30, 5, status="preliminary")
    assert missing(qsofa(vital("resp_rate", 18, 61), newer, *rest())) == {"resp_rate": "stale"}
    pair = [vital("resp_rate", 18), vital("resp_rate", 24)]
    assert missing(qsofa(*pair, newer, *rest())) == {"resp_rate": "conflicting"}


def test_newer_unusable_reading_of_another_input_does_not_matter():
    out = qsofa(vital("resp_rate", 18, 20), vital("weight_kg", 70, 5, status="preliminary"), *rest())
    assert missing(out) == {}


def test_every_score_refuses_a_newer_unusable_reading():
    weight = [vital("weight_kg", 70, 20), vital("weight_kg", 90, 5, status="preliminary"), vital("height_cm", 170)]
    out = fhir.bmi_from_bundle(bundle(*weight), as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out) == {"weight_kg": NEWER}
    # A panel with one unusable part: its systolic is not paired with an older diastolic.
    panel = obs("85354-9", 0, "", 5)
    del panel["valueQuantity"]
    panel["component"] = [
        {"code": coded("8480-6"), "valueQuantity": qty(85, "mm[Hg]")},
        {"code": coded("8462-4"), "valueQuantity": {**qty(50, "mm[Hg]"), "comparator": "<"}},
    ]
    assert missing(curb_pressures(panel, vital("sbp", 120, 20), vital("dbp", 80, 20))) == {"dbp": NEWER}


def test_different_values_at_the_same_time_conflict():
    pair = [vital("resp_rate", 18), vital("resp_rate", 24)]
    assert missing(qsofa(*pair, *rest())) == {"resp_rate": "conflicting"}
    same = qsofa(pair[0] | {"id": "first"}, pair[0] | {"id": "second"}, *rest())
    assert missing(same) == {} and same["inputs"]["resp_rate"]["source"] == "Observation/first"


# Each is at the same time as a usable rate of 18.
@pytest.mark.parametrize(
    "change, conflict",
    [
        ({"valueQuantity": {**qty(30, "/min"), "comparator": ">"}}, True),
        ({"valueQuantity": {**qty(18, "/min"), "comparator": ">"}}, True),
        ({"valueQuantity": {**qty(18, "/min"), "comparator": "<"}}, True),
        ({"valueQuantity": {**qty(18.1, "/min"), "comparator": ">="}}, True),
        ({"valueQuantity": {**qty(17.9, "/min"), "comparator": "<="}}, True),
        ({"valueQuantity": {**qty(17.9, "/min"), "comparator": ">"}}, False),
        ({"valueQuantity": {**qty(18.1, "/min"), "comparator": "<"}}, False),
        ({"valueQuantity": {**qty(18, "/min"), "comparator": ">="}}, False),
        ({"valueQuantity": {**qty(18, "/min"), "comparator": "<="}}, False),
        ({"valueQuantity": {**qty(30, "/min"), "comparator": "about"}}, False),  # not a FHIR R4 code
        ({"valueQuantity": {**qty(30, "/min"), "comparator": ["<"]}}, False),
        ({"valueQuantity": qty(300, "/min")}, True),
        ({"valueQuantity": qty(Decimal("1e400"), "/min")}, True),
        ({"valueQuantity": qty(Decimal("18.00000000000000001"), "/min")}, True),
        ({"status": "unknown"}, True),
        ({"subject": None}, True),
        ({"modifierExtension": [{"url": "http://example.org/unknown"}]}, True),
        ({"issued": "yesterday"}, True),
        ({"issued": "2026-01-10T11:00:00Z"}, True),  # before it was observed
        ({"status": "unknown", "valueQuantity": qty(18, "/min")}, False),
        # An interim result is replaced by the final one, and a focus is not the patient.
        ({"status": "preliminary"}, False),
        ({"status": "registered"}, False),
        ({"focus": [{"reference": "Device/1"}]}, False),
        # Nothing that can be compared.
        ({"valueQuantity": qty(30, "/s")}, False),
        ({"valueQuantity": None}, False),
        ({"valueQuantity": qty(float("nan"), "/min")}, False),
        ({"dataAbsentReason": {"text": "error"}}, False),
    ],
)
def test_skipped_reading_at_the_same_time_conflicts_only_if_it_states_something_else(change, conflict):
    pair = [vital("resp_rate", 18), vital("resp_rate", 30) | change]
    for order in (pair, pair[::-1]):
        out = qsofa(*order, *rest())
        assert missing(out) == ({"resp_rate": "conflicting"} if conflict else {})
        assert len(out["issues"]) == 1


def test_skipped_copy_in_another_unit_is_compared_after_conversion():
    def out(mg_dl, comparator):
        copy = obs("3094-0", mg_dl, "mg/dL")
        copy["valueQuantity"]["comparator"] = comparator
        bundled = bundle(*curb_resources(obs("22664-7", 10, "mmol/L")), copy)
        confusion = fhir.Reading(False, AS_OF, "clinician entry")
        return missing(fhir.curb65_from_bundle(bundled, as_of=AS_OF, max_age=MAX_AGE, confusion=confusion))

    assert out(28.014, ">=") == {}  # exactly 10 mmol/L
    assert out(28.014, ">") == {"urea_mmol_l": "conflicting"}


def test_skipped_part_of_a_panel_conflicts_with_a_pressure_from_the_same_time():
    panel = obs("85354-9", 0, "")
    del panel["valueQuantity"]
    panel["component"] = [{"code": coded("8480-6"), "valueQuantity": {**qty(90, "mm[Hg]"), "comparator": "<"}}]
    out = qsofa(vital("resp_rate", 18), vital("gcs", 15), vital("sbp", 120), panel)
    assert missing(out) == {"sbp": "conflicting"}


def test_skipped_date_is_not_taken_for_the_same_moment():
    # 11 January begins at 10:00Z on the 10th at UTC+14, the moment of the usable reading.
    used, dated = vital("resp_rate", 18, 120), vital("resp_rate", 30, effectiveDateTime="2026-01-11")
    out = qsofa(used, dated, *rest(), max_age=dict.fromkeys(MAX_AGE, 3 * HOUR))
    assert missing(out) == {"resp_rate": UNKNOWN}


def test_tiny_difference_across_a_threshold_conflicts_in_any_order():
    readings = [vital("sbp", 100), vital("sbp", 100.00000001)]  # one scores a point, the other does not
    for order in (readings, readings[::-1]):
        assert missing(qsofa(vital("resp_rate", 18), vital("gcs", 15), *order)) == {"sbp": "conflicting"}


def test_later_data_never_changes_an_earlier_score():
    past = [vital("resp_rate", 18), *rest()]
    before = qsofa(*past)
    for change in ({}, *UNUSABLE):
        after = qsofa(*past, vital("resp_rate", 40, -5, **change))
        assert (before["result"], before["inputs"]) == (after["result"], after["inputs"])


# --- confusion and age are never guessed --------------------------------------


@pytest.mark.parametrize(
    "reading, reason",
    [
        (None, "not_found"),
        (fhir.Reading(None, AS_OF, "x"), "unusable"),
        (fhir.Reading(True, AS_OF, ""), "unusable"),
        (fhir.Reading(True, AS_OF.replace(tzinfo=None), "x"), "unusable"),
        (fhir.Reading(True, AS_OF + HOUR, "x"), "unusable"),
        (fhir.Reading(True, AS_OF - 2 * HOUR, "x"), "stale"),
    ],
)
def test_confusion_needs_a_fresh_explicit_reading(reading, reason):
    assert missing(curb(obs("22664-7", 5, "mmol/L"), confusion=reading)) == {"confusion": reason}


def test_confusion_freshness_limit_is_inclusive():
    assert missing(curb(obs("22664-7", 5, "mmol/L"), confusion=fhir.Reading(True, AS_OF - HOUR, "x"))) == {}


# In New York 01:00 to 02:00 happens twice on 1 November 2026: first at UTC-4, then (fold=1) at UTC-5.
@pytest.mark.parametrize(
    "observed, as_of, reason",
    [
        ((1, 15, 1), (1, 45, 0), "unusable"),  # 06:15Z is 30 minutes after 05:45Z
        ((1, 45, 0), (1, 45, 1), "fresh"),  # exactly one hour old
        ((1, 44, 0), (1, 45, 1), "stale"),  # 61 minutes old
        ((1, 45, 0), (1, 15, 1), "fresh"),  # 30 minutes old, though the clock reads earlier
    ],
)
def test_confusion_age_is_real_time_when_clocks_go_back(observed, as_of, reason):
    new_york = ZoneInfo("America/New_York")
    observed, as_of = (datetime(2026, 11, 1, h, m, tzinfo=new_york, fold=fold) for h, m, fold in (observed, as_of))
    out = fhir.curb65_from_bundle(
        bundle(), as_of=as_of, max_age=MAX_AGE, confusion=fhir.Reading(True, observed, "clinician entry")
    )
    assert missing(out).get("confusion", "fresh") == reason


@pytest.mark.parametrize(
    "born, expected",
    [("2025-01-11", {}), ("1896-01-10", {}), ("1895-01-10", {"age": "unusable"}), ("2026-01-11", {"age": "unusable"})],
)
def test_age_is_accepted_from_0_to_130_years(born, expected):
    assert missing(curb(obs("22664-7", 5, "mmol/L"), born=born)) == expected


def test_age_is_not_read_from_a_patient_with_an_unknown_modifier():
    changed = patient() | {"modifierExtension": [{"url": "http://example.org/unknown"}]}
    out = fhir.curb65_from_bundle(bundle(changed), as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out)["age"] == "unusable"


@pytest.mark.parametrize(
    "born, reason",
    [(None, "not_found"), ("1961", "unusable"), ("1961-01", "unusable"), ("2027-01-01", "unusable")],
)
def test_age_needs_a_full_past_birth_date(born, reason):
    assert missing(curb(obs("22664-7", 5, "mmol/L"), born=born)) == {"age": reason}


# --- bundles that must be refused ----------------------------------------------


@pytest.mark.parametrize(
    "resources, extra, message",
    [
        ([vital("resp_rate", 18), vital("sbp", 120, subject={"reference": "Patient/other"})], {}, "more than one"),
        ([patient(), patient(id="other")], {}, "more than one"),
        ([patient(id="other"), vital("resp_rate", 18)], {}, "does not match"),
        ([], {"type": "history"}, "Bundle.type"),
        ([], {"link": [{"relation": "next", "url": "http://example.org"}]}, "further pages"),
        ([], {"link": [{"relation": "previous", "url": "http://example.org"}]}, "further pages"),
        ([], {"link": [{"relation": "prev", "url": "http://example.org"}]}, "further pages"),
        ([], {"resourceType": "Patient"}, "Bundle is required"),
    ],
)
def test_unsafe_bundles_raise(resources, extra, message):
    with pytest.raises(ValueError, match=message):
        qsofa(*resources, **extra)


@pytest.mark.parametrize("kind", ["searchset", "collection", "document"])
def test_documented_bundle_types_are_accepted(kind):
    assert missing(qsofa(vital("resp_rate", 18), *rest(), type=kind)) == {}


@pytest.mark.parametrize("not_a_bundle", [None, [], "Bundle"])
def test_something_other_than_an_object_is_refused(not_a_bundle):
    with pytest.raises(ValueError, match="Bundle is required"):
        fhir.qsofa_from_bundle(not_a_bundle, as_of=AS_OF, max_age=MAX_AGE)


def test_patient_matches_by_full_url():
    ref = {"reference": "urn:uuid:1"}
    b = bundle(patient(), *[{**r, "subject": ref} for r in (vital("resp_rate", 18), *rest())])
    b["entry"][0]["fullUrl"] = "urn:uuid:1"
    assert fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)["status"] == "complete"


@pytest.mark.parametrize("kind", [None, "Patient", "http://hl7.org/fhir/StructureDefinition/Patient"])
def test_subject_may_state_that_it_is_a_patient(kind):
    subject = {"reference": "Patient/synthetic", "type": kind}
    assert missing(qsofa(vital("resp_rate", 18, subject=subject), *rest())) == {}


@pytest.mark.parametrize("urn", ["urn:uuid:255aaf22-c602-4f38-9506-1082f3a75bc4", "urn:oid:1.2.3"])
@pytest.mark.parametrize("subject_resource", [None, {"resourceType": "Group", "type": "person", "actual": True}])
def test_urn_subject_must_be_a_patient_in_the_bundle(urn, subject_resource):
    readings = [{**r, "subject": {"reference": urn}} for r in (vital("resp_rate", 18), *rest())]
    b = bundle(*readings)
    if subject_resource:
        b["entry"].append({"fullUrl": urn, "resource": subject_resource})
    with pytest.raises(ValueError, match="not shown to be a Patient"):
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    # A Patient that is a different entry does not vouch for it either.
    b["entry"].append({"fullUrl": "urn:uuid:1", "resource": patient()})
    with pytest.raises(ValueError, match="does not match"):
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)


def two_server_bundle(patient_url, observation_url, reference):
    resources = [{**r, "subject": {"reference": reference}} for r in (vital("resp_rate", 18), *rest())]
    b = bundle(patient(), *resources)
    for entry, url in zip(b["entry"], [patient_url] + [observation_url] * 3):
        if url:
            entry["fullUrl"] = url
    return b


A, B = "https://a.example/fhir", "https://b.example/fhir"


# The same id on two servers is two people. A relative reference belongs to the server of its own entry.
@pytest.mark.parametrize(
    "patient_url, observation_url, reference",
    [
        (f"{A}/Patient/synthetic", None, f"{B}/Patient/synthetic"),
        (f"{A}/Patient/synthetic", f"{B}/Observation/1", "Patient/synthetic"),
        (None, None, f"{B}/Patient/synthetic"),  # nothing says which server the Patient came from
    ],
)
def test_same_patient_id_on_another_server_is_refused(patient_url, observation_url, reference):
    with pytest.raises(ValueError, match="does not match"):
        fhir.qsofa_from_bundle(
            two_server_bundle(patient_url, observation_url, reference), as_of=AS_OF, max_age=MAX_AGE
        )


@pytest.mark.parametrize(
    "patient_url, observation_url, reference",
    [
        (f"{A}/Patient/synthetic", f"{A}/Observation/1", "Patient/synthetic"),
        (f"{A}/Patient/synthetic", f"{A}/Observation/1", f"{A}/Patient/synthetic"),
        (f"{A}/Patient/synthetic", None, f"{A}/Patient/synthetic"),
        # No entry names a server, so there is nothing to tell apart.
        (None, None, "Patient/synthetic"),
        ("urn:uuid:1", "urn:uuid:2", "Patient/synthetic"),
    ],
)
def test_patient_matches_on_the_same_server(patient_url, observation_url, reference):
    b = two_server_bundle(patient_url, observation_url, reference)
    assert fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)["status"] == "complete"


# FHIR gives a relative reference no meaning if its own entry has no RESTful fullUrl.
@pytest.mark.parametrize("observation_url", [None, 5, "urn:uuid:2"])
def test_relative_subject_of_unknown_server_does_not_match_a_patient_on_a_known_one(observation_url):
    b = two_server_bundle(f"{A}/Patient/synthetic", observation_url, "Patient/synthetic")
    with pytest.raises(ValueError, match="may be on another server") as error:
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    assert "synthetic" not in str(error.value) and "a.example" not in str(error.value)


def test_one_observation_of_unknown_server_is_not_combined_with_the_others():
    b = two_server_bundle(f"{A}/Patient/synthetic", f"{A}/Observation/1", "Patient/synthetic")
    del b["entry"][2]["fullUrl"]
    with pytest.raises(ValueError, match="more than one"):
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)


def test_full_urls_that_name_a_server_in_an_unsupported_way_are_not_ignored():
    # Without the check, both servers would be forgotten and two people combined.
    b = two_server_bundle(None, f"{A}/Observation/1/_history/1", "Patient/synthetic")
    b["entry"][1]["fullUrl"] = f"{B}/Observation/1/_history/1"
    out = fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out) == dict.fromkeys(["resp_rate", "sbp", "gcs"], "unusable")
    assert {i["reason"] for i in out["issues"]} == {"unsupported_subject"}
    b = two_server_bundle(f"{A}/Patient/synthetic/_history/1", None, "Patient/synthetic")
    with pytest.raises(ValueError, match="does not agree"):
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)


# Neither an absent id nor one that is not text is a name, so no text can match it.
@pytest.mark.parametrize("patient_id, reference", [(None, "Patient/None"), (7, "Patient/7"), (True, "Patient/True")])
@pytest.mark.parametrize("patient_url", [None, "urn:uuid:1", f"{A}/Patient/synthetic"])
def test_patient_without_a_usable_id_matches_no_relative_reference(patient_id, reference, patient_url):
    b = two_server_bundle(patient_url, None, reference)
    b["entry"][0]["resource"]["id"] = patient_id
    with pytest.raises(ValueError, match="does not match"):
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)


def test_patient_without_an_id_still_matches_by_full_url():
    b = two_server_bundle(f"{A}/Patient/synthetic", f"{A}/Observation/1", "Patient/synthetic")
    del b["entry"][0]["resource"]["id"]
    assert fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)["status"] == "complete"


@pytest.mark.parametrize("reference", ["Patient/synthetic", f"{A}/Patient/synthetic", f"{A}/Patient/other"])
def test_patient_whose_id_and_full_url_disagree_is_refused(reference):
    b = two_server_bundle(f"{A}/Patient/other", None, reference)
    with pytest.raises(ValueError, match="does not agree") as error:
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    assert "synthetic" not in str(error.value) and "other" not in str(error.value)


def test_relative_references_from_two_servers_are_two_patients():
    b = two_server_bundle(None, f"{A}/Observation/1", "Patient/synthetic")
    del b["entry"][0]  # no Patient resource to compare with
    b["entry"][0]["fullUrl"] = f"{B}/Observation/1"
    with pytest.raises(ValueError, match="more than one"):
        fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)


def test_contained_patients_with_the_same_local_id_are_never_combined():
    def own_patient(name, value, born):
        return vital(name, value, contained=[patient(born, id="p")], subject={"reference": "#p"})

    b = bundle(own_patient("weight_kg", 70, "1981-01-01"), own_patient("height_cm", 170, "1982-01-01"))
    out = fhir.bmi_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out) == {"weight_kg": "unusable", "height_cm": "unusable"}
    assert {i["reason"] for i in out["issues"]} == {"unsupported_subject"}


def test_versioned_references_from_two_servers_are_never_combined():
    b = two_server_bundle(None, f"{A}/Observation/1", "Patient/synthetic/_history/2")
    b["entry"][1]["fullUrl"] = f"{B}/Observation/1"
    out = fhir.qsofa_from_bundle(b, as_of=AS_OF, max_age=MAX_AGE)
    assert missing(out) == dict.fromkeys(["resp_rate", "sbp", "gcs"], "unusable")


def test_as_of_and_max_age_are_mandatory_and_checked():
    with pytest.raises(ValueError, match="timezone-aware"):
        qsofa(as_of=AS_OF.replace(tzinfo=None))
    with pytest.raises(ValueError, match="timezone-aware"):
        qsofa(as_of=AS_OF.isoformat())
    with pytest.raises(ValueError, match="'gcs'"):
        qsofa(max_age=MAX_AGE | {"gcs": timedelta(seconds=-1)})
    now = [vital(name, value, 0) for name, value in (("resp_rate", 18), ("sbp", 120), ("gcs", 15))]
    assert missing(qsofa(*now, max_age=dict.fromkeys(MAX_AGE, timedelta(0)))) == {}  # zero is a valid limit
    with pytest.raises(ValueError, match="'gcs'"):
        qsofa(max_age={"resp_rate": HOUR, "sbp": HOUR})


# --- blood pressure panels without a pressure ------------------------------------


def bp_panel(minutes_ago, components=None, **extra):
    """A panel with the given {input name: value}; no `component` at all if None."""
    panel = obs("85354-9", 0, "", minutes_ago, **extra)
    del panel["valueQuantity"]
    if components is not None:
        panel["component"] = [
            {"code": coded(CODES[name][0]), "valueQuantity": qty(value, "mm[Hg]")} for name, value in components.items()
        ]
    return panel


def qsofa_pressure(*pressures):
    return qsofa(vital("resp_rate", 18), vital("gcs", 15), *pressures)


@pytest.mark.parametrize(
    "panel",
    [
        bp_panel(5, dataAbsentReason={"text": "error"}),
        bp_panel(5),
        bp_panel(5, {}),
        bp_panel(5, {"dbp": 40}),
        bp_panel(5) | {"component": [{"code": {"text": "Systolic"}, "valueQuantity": qty(80, "mm[Hg]")}]},
    ],
)
def test_newer_panel_without_a_systolic_is_not_hidden_by_an_older_reading(panel):
    for order in ([panel, vital("sbp", 120, 50)], [vital("sbp", 120, 50), panel]):
        out = qsofa_pressure(*order)
        assert missing(out) == {"sbp": NEWER}
        assert out["issues"] == [
            {
                "input": "sbp",
                "source": "Observation/85354-9-5",
                "reason": "no_value",
                "observed_at": "2026-01-10T11:55:00+00:00",
            }
        ]
    assert missing(qsofa_pressure(panel)) == {"sbp": "unusable"}


def test_newer_panel_without_a_diastolic_is_noticed_too():
    out = curb_pressures(vital("sbp", 120, 50), vital("dbp", 80, 50), bp_panel(5, {"sbp": 85}))
    assert missing(out) == {"dbp": NEWER}
    assert out["inputs"]["sbp"]["value"] == 85


@pytest.mark.parametrize(
    "panel",
    [
        bp_panel(50),  # older than the reading
        bp_panel(10),  # same time: it states nothing that contradicts it, e.g. it only groups readings (hasMember)
        bp_panel(5, status="entered-in-error"),
        bp_panel(5, issued="2026-01-10T12:00:01Z"),  # not known at as_of
    ],
)
def test_panel_without_pressures_that_cannot_hide_a_newer_one_is_only_listed(panel):
    out = qsofa_pressure(vital("sbp", 120), panel)
    assert missing(out) == {}
    assert [i["input"] for i in out["issues"]] == ["sbp"]


def test_complete_panel_and_other_observations_report_nothing_absent():
    assert qsofa_pressure(bp_panel(5, {"sbp": 120, "dbp": 80}))["issues"] == []
    assert curb_pressures(bp_panel(5, {"sbp": 120, "dbp": 80}))["issues"] == []
    assert curb_pressures(vital("sbp", 120), vital("dbp", 80))["issues"] == []


# --- blood pressure pairs ------------------------------------------------------


def curb_pressures(*pressures):
    return fhir.curb65_from_bundle(
        bundle(patient(), vital("resp_rate", 18), obs("22664-7", 5, "mmol/L"), *pressures),
        as_of=AS_OF,
        max_age=MAX_AGE,
        confusion=fhir.Reading(False, AS_OF, "clinician entry"),
    )


@pytest.mark.parametrize("sbp, dbp", [(70, 120), (80, 80)])
def test_systolic_not_above_diastolic_gives_no_score_and_names_both(sbp, dbp):
    older = [vital("sbp", 120, 30), vital("dbp", 80, 30)]  # valid, but must not hide the newest pair
    out = curb_pressures(vital("sbp", sbp), vital("dbp", dbp), *older)
    assert missing(out) == {"sbp": "sbp_not_above_dbp", "dbp": "sbp_not_above_dbp"}


def test_one_missing_pressure_keeps_its_own_reason():
    assert missing(curb_pressures(vital("sbp", 70))) == {"dbp": "not_found"}
    assert missing(curb_pressures(vital("dbp", 120))) == {"sbp": "not_found"}
    assert missing(curb_pressures(vital("sbp", 81), vital("dbp", 80))) == {}


# --- consistency with the HTTP API ---------------------------------------------


@pytest.mark.parametrize(
    "model, name",
    [(main.Curb65In, n) for n in ("resp_rate", "sbp", "dbp", "urea_mmol_l")]
    + [(main.BmiIn, n) for n in ("weight_kg", "height_cm")],
)
def test_ranges_match_the_request_models(model, name):
    valid = {"confusion": False, "urea_mmol_l": 5, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40}
    valid |= {"weight_kg": 70, "height_cm": 170}
    spec = fhir._INPUTS[name]
    model(**valid | {name: spec.high})
    model(**valid | {name: 0.001 if spec.positive else spec.low})
    for bad in (spec.high + 0.001, 0 if spec.positive else spec.low - 0.001):
        with pytest.raises(ValidationError):
            model(**valid | {name: bad})
