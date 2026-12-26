"""The web form must not offer a finding nobody entered, and must match the API's fields and limits."""

from html.parser import HTMLParser

import pytest

from app import main

MODELS = {
    "news2": main.News2In,
    "curb65": main.Curb65In,
    "qsofa": main.QsofaIn,
    "bmi": main.BmiIn,
    "mews": main.MewsIn,
}


class FormParser(HTMLParser):
    """Collect {score: {field name: attributes}}; a select also gets its options."""

    def __init__(self):
        super().__init__()
        self.forms = {}
        self.methods = {}
        self._fields = self._select = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.methods[attrs["data-score"]] = attrs.get("method")
            self._fields = self.forms[attrs["data-score"]] = {}
        elif tag in ("input", "select") and self._fields is not None:
            self._fields[attrs["name"]] = self._select = {**attrs, "tag": tag, "options": []}
        elif tag == "option":
            self._select["options"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "form":
            self._fields = None


def parse():
    parser = FormParser()
    parser.feed((main.STATIC_DIR / "index.html").read_text(encoding="utf-8"))
    return parser


PAGE = parse()
FORMS = PAGE.forms
FIELDS = [(score, name) for score, fields in FORMS.items() for name in fields]


@pytest.mark.parametrize("score", MODELS)
def test_form_has_exactly_the_api_fields(score):
    assert set(FORMS[score]) == set(MODELS[score].model_fields)


@pytest.mark.parametrize("score", MODELS)
def test_form_never_puts_observations_in_the_url(score):
    # Without JavaScript the browser submits the form itself, and the default method is GET.
    assert PAGE.methods[score] == "post"


@pytest.mark.parametrize("score, name", FIELDS)
def test_no_finding_is_preset(score, name):
    field = FORMS[score][name]
    assert "required" in field
    if field["tag"] == "input":
        assert field["type"] == "number"  # an unticked checkbox would read as "no"
        assert "value" not in field
        return
    assert not any("selected" in option for option in field["options"])
    # The first option is what the browser preselects. Scale 1 is the published default.
    assert field["options"][0]["value"] == ("1" if name == "spo2_scale" else "")


@pytest.mark.parametrize("score, name", [(s, n) for s, n in FIELDS if FORMS[s][n]["tag"] == "input"])
def test_input_limits_match_the_api(score, name):
    limits = {}
    for constraint in MODELS[score].model_fields[name].metadata:
        limits |= {key: getattr(constraint, key) for key in ("ge", "gt", "le") if hasattr(constraint, key)}
    low, high = (float(FORMS[score][name][key]) for key in ("min", "max"))
    assert high == limits["le"]
    if "gt" in limits:  # HTML has no exclusive minimum, so the form must start above it
        assert low > limits["gt"]
    else:
        assert low == limits["ge"]


@pytest.mark.parametrize("score, name", [("news2", "consciousness"), ("mews", "avpu")])
def test_consciousness_options_match_the_api(score, name):
    options = [option["value"] for option in FORMS[score][name]["options"] if option["value"]]
    assert options == list(MODELS[score].model_fields[name].annotation.__args__)


@pytest.mark.parametrize("score", ["news2", "mews"])
def test_steps_match_the_chart_resolution(score):
    steps = {name: field["step"] for name, field in FORMS[score].items() if field["tag"] == "input"}
    assert steps.pop("temperature_c") == "0.1"
    assert set(steps.values()) == {"1"}
