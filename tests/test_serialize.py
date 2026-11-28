from fusion_blocks import serialize


class Value:
    def __init__(self, object_type, value=None, choices=None):
        self.objectType = "adsk::cam::" + object_type
        self.value = value
        self._choices = choices

    def getChoices(self):
        if self._choices is None:
            raise RuntimeError("not a choice")
        names = [c[0] for c in self._choices]
        values = [c[1] for c in self._choices]
        return True, names, values


class Param:
    def __init__(self, name, value, title=None, expression="", editable=True):
        self.name = name
        self.title = title or name
        self.expression = expression
        self.isEditable = editable
        self.value = value


class Broken:
    """A parameter whose getters raise, like a Fusion object gone stale."""

    @property
    def name(self):
        raise RuntimeError("stale")

    @property
    def value(self):
        raise RuntimeError("stale")


class Collection:
    def __init__(self, items):
        self._items = items

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]


def test_short_type():
    assert serialize.short_type("adsk::cam::FloatParameterValue") == "FloatParameterValue"
    assert serialize.short_type("") == ""
    assert serialize.short_type(None) == ""


def test_float_parameter():
    p = Param("stepover", Value("FloatParameterValue", 0.254), "Stepover", "0.1 in")
    d = serialize.serialize_parameter(p)
    assert d == {"name": "stepover", "title": "Stepover", "expression": "0.1 in",
                 "isEditable": True, "valueType": "FloatParameterValue",
                 "kind": "float", "value": 0.254}


def test_boolean_and_integer():
    assert serialize.serialize_parameter(Param("b", Value("BooleanParameterValue", True)))["kind"] == "boolean"
    d = serialize.serialize_parameter(Param("n", Value("IntegerParameterValue", 3)))
    assert d["kind"] == "integer" and d["value"] == 3


def test_choice_parameter():
    v = Value("ChoiceParameterValue", "climb", choices=[("Climb", "climb"), ("Conventional", "conventional")])
    d = serialize.serialize_parameter(Param("direction", v))
    assert d["kind"] == "choice"
    assert d["value"] == "climb"
    assert d["choices"] == [{"name": "Climb", "value": "climb"},
                            {"name": "Conventional", "value": "conventional"}]


def test_geometry_parameter_has_no_value():
    d = serialize.serialize_parameter(Param("contours", Value("CadContours2dParameterValue", object())))
    assert d["kind"] == "geometry"
    assert "value" not in d


def test_unknown_value_type():
    d = serialize.serialize_parameter(Param("x", Value("SomethingNewParameterValue", 1)))
    assert d["kind"] == "other"


def test_non_primitive_value_becomes_string():
    d = serialize.serialize_parameter(Param("s", Value("StringParameterValue", object())))
    assert isinstance(d["value"], str)


def test_broken_parameter_does_not_raise():
    d = serialize.serialize_parameter(Broken())
    assert d["name"] is None and d["kind"] == "unknown"


def test_serialize_collection_sorted():
    params = Collection([
        Param("zeta", Value("FloatParameterValue", 1.0)),
        Param("alpha", Value("FloatParameterValue", 2.0)),
    ])
    out = serialize.serialize_parameters(params)
    assert [p["name"] for p in out] == ["alpha", "zeta"]


def test_iter_plain_list():
    assert list(serialize.iter_collection([1, 2])) == [1, 2]
    assert list(serialize.iter_collection(None)) == []


def test_nan_becomes_none():
    d = serialize.serialize_parameter(Param("x", Value("FloatParameterValue", float("nan"))))
    assert d["value"] is None
    assert serialize.to_jsonable(float("inf")) is None


def test_choices_two_tuple_and_errors():
    class Two:
        objectType = "adsk::cam::ChoiceParameterValue"
        value = "a"
        def getChoices(self):
            return (["A", "B"], ["a", "b"])

    class Weird(Two):
        def getChoices(self):
            return True

    d = serialize.serialize_parameter(Param("x", Two()))
    assert d["choices"] == [{"name": "A", "value": "a"}, {"name": "B", "value": "b"}]
    d = serialize.serialize_parameter(Param("x", Weird()))
    assert d["choices"] is None and "unexpected" in d["choicesError"]


def test_choice_values_are_unquoted():
    v = Value("ChoiceParameterValue", "from top", choices=[("Top height", "'from top'"), ("Odd", "plain")])
    d = serialize.serialize_parameter(Param("bottomHeight_mode", v))
    assert [c["value"] for c in d["choices"]] == ["from top", "plain"]
