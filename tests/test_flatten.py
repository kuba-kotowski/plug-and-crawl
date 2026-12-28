"""Cases described in docs/flat_list.md"""
from plugandcrawl.plug.template import Template
from plugandcrawl.plug.flatten import flatten_output

DATA = {
    "url": "u",
    "periods": [
        {"period": "1st", "events": [{"time": 8}, {"time": 14}]},
        {"period": "2nd", "events": [{"time": 46}]},
    ],
}

URL = {"name": "url", "find": {"css": "x"}, "read": {"kind": "text"}}  # plain field, repeated in every row


def block(name, fields, **options):
    return {"name": name, "options": {"multiple": True, **options}, "find": {"css": "x"}, "read": {"fields": fields}}


def leaf(name):
    return {"name": name, "read": {"kind": "text"}}


def flatten(data, *fields):
    return flatten_output(
        Template.model_validate({"info": {"name": "t"}, "fields": [URL, *fields]}), data
    )


def periods(events_options, **options):
    return block("periods", [leaf("period"), block("events", [leaf("time")], **events_options)], **options)


def test_only_inner_flat():
    assert flatten(DATA, periods({"flat": True})) == {
        "url": "u",
        "periods": [
            [{"period": "1st", "_idx_events": 1, "time": 8}, {"period": "1st", "_idx_events": 2, "time": 14}],
            [{"period": "2nd", "_idx_events": 1, "time": 46}],
        ],
    }


def test_both_flat():
    assert flatten(DATA, periods({"flat": True}, flat=True)) == [
        {"url": "u", "_idx_periods": 1, "period": "1st", "_idx_events": 1, "time": 8},
        {"url": "u", "_idx_periods": 1, "period": "1st", "_idx_events": 2, "time": 14},
        {"url": "u", "_idx_periods": 2, "period": "2nd", "_idx_events": 1, "time": 46},
    ]


def test_only_outer_flat_without_index():
    assert flatten(DATA, periods({}, flat=True, add_index=False)) == [
        {"url": "u", "period": "1st", "events": [{"time": 8}, {"time": 14}]},
        {"url": "u", "period": "2nd", "events": [{"time": 46}]},
    ]


def test_flat_siblings_get_source():
    data = {"a": [{"x": 1}], "b": [{"y": 2}]}
    assert flatten(data, block("a", [leaf("x")], flat=True), block("b", [leaf("y")], flat=True)) == [
        {"_idx_a": 1, "_source": "a", "x": 1},
        {"_idx_b": 1, "_source": "b", "y": 2},
    ]


def test_nested_source_is_a_path():
    rows = flatten(DATA, periods({"flat": True, "add_source": True}, flat=True, add_source=True))
    assert {row["_source"] for row in rows} == {"periods.events"}


def test_no_matches_keep_parent_data():
    assert flatten({"url": "u", "periods": []}, periods({}, flat=True)) == {"url": "u"}
