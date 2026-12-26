"""NEWS2 from FHIR bundles. All bundles are synthetic.

Expected points are read from Chart 1 of the RCP report (docs/news2.md), not from the code.
"""

import json

import pytest
from pydantic import ValidationError

from app import fhir, main
from tests.test_fhir import AS_OF, HOUR, bundle, coded, missing, obs, patient, qsofa, vital

VITAL_SIGN = [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs"}]}]
VITALS = {
    "resp_rate": ("9279-1", "/min", 16),
    "spo2": ("59408-5", "%", 97),
    "sbp": ("8480-6", "mm[Hg]", 120),
    "pulse": ("8867-4", "/min", 70),
    "temperature_c": ("8310-5", "Cel", 37.0),
}
ALERT, CONFUSED, VOICE, PAIN, UNRESPONSIVE = "248234008", "130987000", "300202002", "450847001", "422768004"
AIR, OXYGEN = "722742002", "371825009"
MAX_AGE = dict.fromkeys([*VITALS, "consciousness", "on_oxygen"], HOUR)


def snomed(*codes):
    return {"coding": [{"system": "http://snomed.info/sct", "code": c} for c in codes]}


def acvpu(*answers, minutes_ago=10, **extra):
    out = obs("acvpu", 0, "", minutes_ago, valueCodeableConcept=snomed(*answers))
    del out["valueQuantity"]
    return out | {"code": snomed("1104441000000107")} | extra


def oxygen(*codes, minutes_ago=10, **extra):
    out = obs("oxygen", 0, "", minutes_ago)
    del out["valueQuantity"]
    return out | {"code": snomed(*codes)} | extra


def measured(name, value, minutes_ago=10, **extra):
    code, unit, _ = VITALS[name]
    return obs(code, value, unit, minutes_ago, **extra)


def chart(**replace):
    """A full set scoring 0. Replace an input with a list of Observations ([] removes it)."""
    normal = {name: [measured(name, value)] for name, (_, _, value) in VITALS.items()}
    normal |= {"consciousness": [acvpu(ALERT)], "on_oxygen": [oxygen(AIR)]}
    return [o for observations in (normal | replace).values() for o in observations]


def news2(*extra, scale=1, max_age=MAX_AGE, **replace):
    return fhir.news2_from_bundle(bundle(*extra, *chart(**replace)), as_of=AS_OF, max_age=max_age, spo2_scale=scale)


def reasons(out):
    return [issue["reason"] for issue in out["issues"]]


# --- complete scores ---------------------------------------------------------


def test_normal_chart_scores_zero_and_output_is_json():
    out = news2()
    assert out["status"] == "complete" and out["result"]["score"] == 0
    assert out["inputs"]["consciousness"] == {
        "value": "alert",
        "observed_at": "2026-01-10T11:50:00+00:00",
        "source": "Observation/acvpu-10",
        "original": {"system": "http://snomed.info/sct", "code": ALERT},
    }
    assert out["inputs"]["spo2_scale"]["value"] == 1 and out["inputs"]["spo2_scale"]["source"] == "caller"
    json.dumps(out)


def test_every_input_reaches_its_own_parameter():
    readme_example = {"resp_rate": 22, "spo2": 94, "sbp": 105, "pulse": 95, "temperature_c": 38.5}
    out = news2(on_oxygen=[oxygen(OXYGEN)], **{n: [measured(n, v)] for n, v in readme_example.items()})
    assert out["result"]["points"] == {
        "resp_rate": 2, "spo2": 1, "air_or_oxygen": 2, "sbp": 1, "pulse": 1, "consciousness": 0, "temperature": 1,
    }  # fmt: skip
    assert (out["result"]["score"], out["result"]["tier"]) == (8, "high")


@pytest.mark.parametrize(
    "code, level, points",
    [(ALERT, "alert", 0), (CONFUSED, "confusion", 3), (VOICE, "voice", 3), (PAIN, "pain", 3), (UNRESPONSIVE, "unresponsive", 3)],
)
def test_each_acvpu_answer(code, level, points):
    out = news2(consciousness=[acvpu(code)])
    assert out["inputs"]["consciousness"]["value"] == level
    assert out["result"]["points"]["consciousness"] == points


# SpO2 97% scores 0 on scale 1, and on scale 2 scores 0 on air but 3 on oxygen.
@pytest.mark.parametrize("scale, code, spo2, air_or_oxygen", [(1, AIR, 0, 0), (1, OXYGEN, 0, 2), (2, AIR, 0, 0), (2, OXYGEN, 3, 2)])
def test_scale_and_oxygen_select_the_spo2_bands(scale, code, spo2, air_or_oxygen):
    points = news2(scale=scale, on_oxygen=[oxygen(code)])["result"]["points"]
    assert (points["spo2"], points["air_or_oxygen"]) == (spo2, air_or_oxygen)


# --- the oxygen scale is stated, never inferred -------------------------------


def test_scale_must_be_stated():
    with pytest.raises(TypeError, match="spo2_scale"):
        fhir.news2_from_bundle(bundle(*chart()), as_of=AS_OF, max_age=MAX_AGE)
    # Readings that look like scale 2 (90% on oxygen) do not settle it.
    out = news2(scale=None, spo2=[measured("spo2", 90)], on_oxygen=[oxygen(OXYGEN)])
    assert missing(out) == {"spo2_scale": "not_found"}


@pytest.mark.parametrize("scale", [0, 3, True, "1"])
def test_invalid_scale_is_an_error(scale):
    with pytest.raises(ValueError, match="1, 2 or None"):
        news2(scale=scale)


# --- missing, stale and unusable data never become a score --------------------


@pytest.mark.parametrize("name", MAX_AGE)
def test_each_missing_or_stale_input_is_named(name):
    assert missing(news2(**{name: []})) == {name: "not_found"}
    assert missing(news2(max_age=MAX_AGE | {name: HOUR / 60})) == {name: "stale"}
    with pytest.raises(ValueError, match=name):
        news2(max_age={k: v for k, v in MAX_AGE.items() if k != name})


def test_all_missing_inputs_are_listed_together():
    assert missing(news2(scale=None, **{name: [] for name in MAX_AGE})) == dict.fromkeys([*MAX_AGE, "spo2_scale"], "not_found")


@pytest.mark.parametrize(
    "observation, reason",
    [
        (acvpu(ALERT, dataAbsentReason={"text": "asleep"}), "no_value"),
        (acvpu(ALERT, valueCodeableConcept=None), "no_value"),
        (acvpu(ALERT, valueCodeableConcept={"text": "Alert"}), "unsupported_value"),
        (acvpu("419284004"), "unsupported_value"),
        (acvpu(ALERT, valueCodeableConcept={"coding": [{"system": "http://example.org", "code": ALERT}]}), "unsupported_value"),
        (acvpu(ALERT, CONFUSED), "ambiguous_value"),
        (acvpu(ALERT, status="preliminary"), "status_not_final"),
    ],
)
def test_unusable_consciousness(observation, reason):
    out = news2(consciousness=[observation])
    assert missing(out) == {"consciousness": "unusable"} and reasons(out) == [reason]


@pytest.mark.parametrize(
    "observation, reason",
    [
        (oxygen(OXYGEN, valueBoolean=False), "unexpected_value"),
        (oxygen(AIR, valueCodeableConcept=snomed(OXYGEN)), "unexpected_value"),
        (oxygen(AIR, dataAbsentReason={"text": "unknown"}), "no_value"),
        (oxygen(AIR, OXYGEN), "ambiguous_code"),
        (oxygen(AIR, status="entered-in-error"), "status_not_final"),
    ],
)
def test_unusable_oxygen_status(observation, reason):
    out = news2(on_oxygen=[observation])
    assert missing(out) == {"on_oxygen": "unusable"} and reasons(out) == [reason]


@pytest.mark.parametrize(
    "other",
    [
        vital("gcs", 15),
        obs("80288-4", 0, "", valueCodeableConcept={"coding": [{"system": "http://loinc.org", "code": "LA9340-6"}]}),
    ],
)
def test_consciousness_is_not_derived_from_other_scales(other):
    assert missing(news2(consciousness=[other])) == {"consciousness": "not_found"}


def test_findings_at_the_same_time_conflict_and_the_newest_wins():
    out = news2(consciousness=[acvpu(ALERT), acvpu(CONFUSED)], on_oxygen=[oxygen(AIR), oxygen(OXYGEN)])
    assert missing(out) == {"consciousness": "conflicting", "on_oxygen": "conflicting"}
    out = news2(consciousness=[acvpu(CONFUSED, minutes_ago=5), acvpu(ALERT)], on_oxygen=[oxygen(OXYGEN, minutes_ago=5), oxygen(AIR)])
    assert (out["inputs"]["consciousness"]["value"], out["inputs"]["on_oxygen"]["value"]) == ("confusion", True)


def test_empty_value_does_not_contradict_the_oxygen_finding():
    assert news2(on_oxygen=[oxygen(OXYGEN, valueBoolean=None)])["inputs"]["on_oxygen"]["value"] is True


# --- SpO2 codes ----------------------------------------------------------------


def spo2_coded(*codes, **extra):
    return measured("spo2", 95, **extra) | {"code": {"coding": [c for code in codes for c in coded(code)["coding"]]}}


@pytest.mark.parametrize("order", [("2708-6", "59408-5"), ("59408-5", "2708-6")])
def test_both_oxygen_saturation_codes_on_one_observation(order):
    out = news2(spo2=[spo2_coded(*order)])
    assert out["result"]["points"]["spo2"] == 1
    assert out["inputs"]["spo2"]["original"]["loinc"] == "59408-5"


def test_general_saturation_code_needs_the_vital_signs_category():
    assert news2(spo2=[spo2_coded("2708-6", category=VITAL_SIGN)])["result"]["points"]["spo2"] == 1
    out = news2(spo2=[spo2_coded("2708-6")])
    assert missing(out) == {"spo2": "unusable"} and reasons(out) == ["not_pulse_oximetry"]


def test_saturation_also_coded_as_another_vital_sign_is_rejected():
    out = news2(spo2=[spo2_coded("59408-5", "2708-6", "8867-4")], pulse=[])
    assert missing(out) == {"spo2": "unusable", "pulse": "unusable"}
    assert reasons(out) == ["ambiguous_code"] * 2


# --- units and values the chart does not define ---------------------------------


@pytest.mark.parametrize(
    "name, value, unit", [("temperature_c", 98.6, "[degF]"), ("temperature_c", 37, "[degF]"), ("spo2", 0.97, "1"), ("pulse", 1, "/s")]
)
def test_other_units_are_rejected(name, value, unit):
    out = news2(**{name: [obs(VITALS[name][0], value, unit)]})
    assert missing(out) == {name: "unusable"} and reasons(out) == ["unsupported_unit"]


def test_other_documented_pulse_unit_means_the_same():
    assert news2(pulse=[obs("8867-4", 95, "{beats}/min")])["inputs"]["pulse"]["value"] == 95


@pytest.mark.parametrize("name, value", [("spo2", 91.6), ("resp_rate", 20.5), ("sbp", 90.6), ("pulse", 130.6), ("temperature_c", 38.06)])
def test_value_between_bands_is_not_replaced_by_an_older_reading(name, value):
    newest, older = measured(name, value, 5), measured(name, VITALS[name][2], 20)
    assert missing(news2(**{name: [newest, older]})) == {name: "between_chart_bands"}


def test_qsofa_still_accepts_fractional_readings():
    assert qsofa(vital("resp_rate", 22.5), vital("sbp", 120), vital("gcs", 15))["result"]["score"] == 1


# --- a newer reading that cannot be used ------------------------------------------


# 80% scores 3 on either scale. The 97% from an hour ago would score 0 and look reassuring.
@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize(
    "change",
    [
        {"valueQuantity": {"value": 80, "comparator": "<", "system": fhir.UCUM, "code": "%"}},
        {"status": "preliminary"},
        {"valueQuantity": {"value": 80, "unit": "%"}},
    ],
)
def test_low_saturation_that_cannot_be_used_is_not_hidden_by_an_older_normal_one(change, scale):
    older = measured("spo2", 97, 60)
    assert news2(spo2=[older, measured("spo2", 80, 5)], scale=scale)["result"]["points"]["spo2"] == 3
    out = news2(spo2=[older, measured("spo2", 80, 5, **change)], scale=scale)
    assert missing(out) == {"spo2": "newer_reading_unusable"}


@pytest.mark.parametrize(
    "name, readings",
    [
        ("consciousness", [acvpu(ALERT, minutes_ago=20), acvpu("419284004", minutes_ago=5)]),
        ("on_oxygen", [oxygen(AIR, minutes_ago=20), oxygen(OXYGEN, minutes_ago=5, status="preliminary")]),
    ],
)
def test_newer_unusable_finding_is_not_hidden_either(name, readings):
    assert missing(news2(**{name: readings})) == {name: "newer_reading_unusable"}


# At the same time as the normal reading in chart().
@pytest.mark.parametrize(
    "skipped, expected",
    [
        ({"value": 80, "comparator": "<"}, {"spo2": "conflicting"}),
        ({"value": 95, "comparator": ">"}, {}),
    ],
)
def test_limit_reported_beside_a_normal_saturation(skipped, expected):
    limit = measured("spo2", 0, valueQuantity={**skipped, "system": fhir.UCUM, "code": "%"})
    assert missing(news2(limit)) == expected


def test_blood_gas_saturation_does_not_conflict_with_pulse_oximetry():
    out = news2(obs("2708-6", 90, "%"))  # no vital-signs category
    assert missing(out) == {} and reasons(out) == ["not_pulse_oximetry"]


@pytest.mark.parametrize(
    "skipped, expected",
    [
        (acvpu(VOICE, status="unknown"), {"consciousness": "conflicting"}),
        (acvpu(ALERT, VOICE), {"consciousness": "conflicting"}),
        (acvpu(ALERT, status="unknown"), {}),
        (acvpu("419284004"), {}),  # not an ACVPU answer, so it cannot be compared
        (acvpu(VOICE, dataAbsentReason={"text": "error"}), {}),
        (acvpu(VOICE, status="preliminary"), {}),
        (oxygen(OXYGEN, status="unknown"), {"on_oxygen": "conflicting"}),
        (oxygen(AIR, OXYGEN), {"on_oxygen": "conflicting"}),
        (oxygen(OXYGEN, valueBoolean=True), {"on_oxygen": "conflicting"}),
        (oxygen(AIR, status="unknown"), {}),
        (oxygen(OXYGEN, dataAbsentReason={"text": "error"}), {}),
    ],
)
def test_skipped_finding_at_the_same_time_conflicts_only_if_it_states_something_else(skipped, expected):
    out = news2(skipped)
    assert missing(out) == expected and len(out["issues"]) == 1


# --- age ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "born, expected",
    [("2010-01-10", {}), ("2010-01-11", {"age": "under_16"}), ("2015", {"age": "unusable"}), (None, {})],
)
def test_no_score_for_a_patient_known_to_be_under_16(born, expected):
    assert missing(news2(patient(born))) == expected


# --- consistency with the HTTP API ----------------------------------------------


@pytest.mark.parametrize("name", VITALS)
def test_ranges_match_the_request_model(name):
    valid = {n: v for n, (_, _, v) in VITALS.items()} | {"on_oxygen": False, "consciousness": "alert"}
    spec = fhir._INPUTS[name]
    for good in (spec.low, spec.high):
        main.News2In(**valid | {name: good})
    for bad in (spec.low - 1, spec.high + 1):
        with pytest.raises(ValidationError):
            main.News2In(**valid | {name: bad})
