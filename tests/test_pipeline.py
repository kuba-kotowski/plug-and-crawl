import asyncio
from datetime import date, datetime

import pytest

from plugandcrawl import Browser, DefaultParser, Pipeline
from plugandcrawl.plug.template import expand_parse_steps
from plugandcrawl.plug.parser import run_steps

EVENTS_HTML = """
<div class="smv__period-list" aria-label="1st Half">
  <li class="home"><div class="smv__timeBox" aria-label="Minute 8"></div><a class="smv__playerName"> A </a></li>
  <li class="away"><a class="smv__playerName">B</a></li>
</div>
<div class="smv__period-list" aria-label="2nd Half">
  <li class="home"><div class="smv__timeBox" aria-label="Minute 46"></div><a class="smv__playerName">C</a></li>
</div>
"""


def scrape(pipeline, html, parser=None):
    async def run():
        async with Browser() as browser, browser.page() as page:
            await page.set_content(html)
            return await pipeline.run(page, parser)

    return asyncio.run(run())


def pipeline_of(*fields):
    return Pipeline({"info": {"name": "t"}, "fields": list(fields)})


def text(name, css, parse=None, **options):
    return {"name": name, "options": options, "find": {"css": css}, "read": {"kind": "text"}, "parse": parse}


def test_nested_flat_fields():
    pipeline = pipeline_of({
        "name": "periods",
        "options": {"multiple": True, "flat": True, "add_index": False},
        "find": {"css": ".smv__period-list"},
        "read": {"fields": [
            {"name": "custom", "read": {"value": "123456"}},
            {"name": "period", "read": {"attribute": "aria-label"}},
            {
                "name": "events",
                "options": {"multiple": True, "flat": True},
                "find": {"css": "> li"},
                "read": {"fields": [
                    {"name": "side", "read": {"attribute": "class"}},
                    {"name": "time", "find": {"css": ".smv__timeBox"}, "read": {"attribute": "aria-label"}},
                    text("player", ".smv__playerName"),
                ]},
            },
        ]},
    })
    first = {"custom": "123456", "period": "1st Half"}
    assert scrape(pipeline, EVENTS_HTML) == [
        {**first, "_idx_events": 1, "side": "home", "time": "Minute 8", "player": "A"},
        {**first, "_idx_events": 2, "side": "away", "time": None, "player": "B"},
        {"custom": "123456", "period": "2nd Half", "_idx_events": 1,
         "side": "home", "time": "Minute 46", "player": "C"},
    ]


def test_reads_and_selectors():
    pipeline = pipeline_of(
        text("second", "li", nth=1),
        text("all", "li", multiple=True),
        {"name": "xpath", "find": {"xpath": "//ul"}, "read": {"attribute": "id"}},
        {"name": "html", "find": {"css": "p"}, "read": {"kind": "html"}},
    )
    assert scrape(pipeline, "<ul id='u'><li>1</li><li>2</li></ul><p><b>x</b></p>") == {
        "second": "2", "all": ["1", "2"], "xpath": "u", "html": "<b>x</b>",
    }


def test_custom_parser():
    class Parser(DefaultParser):
        async def doubled(self, value):
            return self.to_int(value) * 2

        def to_int(self, value):
            return int(value.replace("x", "7"))

        def currency(self, value, code, decimals=0):
            return f"{value:.{decimals}f} {code}"

    pipeline = pipeline_of(
        text("items", "li", parse="doubled", multiple=True),
        text("one", "p", parse="to_int"),
        text("missing", "nope", parse="doubled"),
        text("price", "p", parse=["to_int", {"currency": "EUR"}]),
        text("named", "p", parse=["to_int", {"currency": {"code": "PLN", "decimals": 1}}]),
        text("default", "nope", parse="doubled", default="-"),
    )
    assert scrape(pipeline, "<li>1</li><li>2</li><p>x</p>", parser=Parser()) == {
        "items": [2, 4], "one": 7, "missing": None, "price": "7 EUR", "named": "7.0 PLN", "default": "-",
    }


def test_missing_fields():
    assert scrape(pipeline_of(text("a", "b", default=0), text("c", "d")), "") == {"a": 0, "c": None}
    with pytest.raises(ValueError, match="Required field 'a'"):
        scrape(pipeline_of(text("a", "b", required=True)), "")


@pytest.mark.parametrize("value, type_, expected", [
    (" a ", "to_str", "a"),
    ("12 pcs", "to_int", 12),
    ("9,99 EUR", "to_float", 9.99),
    ("false", "to_bool", False),
    ("05.06.2024", "to_date", date(2024, 6, 5)),
    ("05.06.2024 18:30", "to_datetime", datetime(2024, 6, 5, 18, 30)),
    ("soon", "to_datetime", None),
    ('{"a": [1]}', "to_json", {"a": [1]}),
    ("[1, 2]", "to_json", [1, 2]),
    ([1, "a"], "to_json", [1, "a"]),
    ("{", "to_json", None),
    (None, "to_json", None),
    ("06/05/2024", {"to_date": "%m/%d/%Y"}, date(2024, 6, 5)),
    ("2024", {"to_date": ["%d.%m.%Y", "%Y"]}, date(2024, 1, 1)),
    ("2024-06-05", {"to_datetime": {"formats": "%Y-%m-%d"}}, datetime(2024, 6, 5)),
    (" 7 pcs", ["to_str", "to_int", "to_bool"], True),
    ("none", ["to_int", "to_str"], None),  # stops at None, otherwise 'None'
])
def test_type_conversion(value, type_, expected):
    assert asyncio.run(run_steps(DefaultParser(), expand_parse_steps(type_), value)) == expected


def test_multiple_values_are_parsed_one_by_one():
    assert asyncio.run(run_steps(DefaultParser(), expand_parse_steps("to_int"), ["1", None], multiple=True)) == [1, None]


def test_json_of_multiple_elements():
    pipeline = pipeline_of(text("data", "li", multiple=True, parse="to_json"))
    assert scrape(pipeline, "<li>[1]</li><li>{</li>") == {"data": [[1], None]}


def test_flat_root_without_matches_is_still_a_list():
    rows = {"name": "rows", "options": {"multiple": True, "flat": True}, "find": {"css": "li"},
            "read": {"fields": [{"name": "v", "read": {"kind": "text"}}]}}
    assert scrape(pipeline_of(rows), "") == []
    assert scrape(pipeline_of(text("title", "h1"), rows), "<h1>T</h1>") == [{"title": "T"}]


def test_iframe():
    html = """<b>outside</b><iframe id="offer" srcdoc="<b>9.99</b><ul><li><i>1</i></li><li><i>2</i></li></ul>"></iframe>"""
    find = lambda css, frame="#offer": {"css": css, "frame": frame}
    kind = {"kind": "text"}
    pipeline = pipeline_of(
        text("outside", "b"),
        {"name": "price", "find": find("b"), "read": kind},
        {"name": "xpath", "find": {"xpath": "//b", "frame": "#offer"}, "read": kind},
        {"name": "items", "options": {"multiple": True}, "find": find("li"),
         "read": {"fields": [{"name": "v", "find": {"css": "i"}, "read": kind}]}},
        {"name": "missing", "find": find("b", "#nope"), "read": kind},
    )
    assert scrape(pipeline, html) == {
        "outside": "outside", "price": "9.99", "xpath": "9.99", "items": [{"v": "1"}, {"v": "2"}], "missing": None,
    }


def test_shadow_dom():
    html = """<div id="host"></div><script>
        document.getElementById("host").attachShadow({mode: "open"}).innerHTML = "<b class='price'>9.99</b>"
    </script>"""
    assert scrape(pipeline_of(text("price", ".price")), html) == {"price": "9.99"}


def test_click_is_required_by_default():
    def with_click(**kwargs):
        setup = [{"action": "click", "kwargs": {"selector": "#nope", "timeout": 100, **kwargs}}]
        return Pipeline({"info": {"name": "t"}, "setup": setup, "fields": [text("a", "b")]})

    with pytest.raises(Exception, match="Timeout"):
        scrape(with_click(), "<b>x</b>")
    assert scrape(with_click(required=False), "<b>x</b>") == {"a": "x"}


@pytest.mark.parametrize("value, expected", [
    ("1,299.99", 1299.99), ("1.299,99 zł", 1299.99), ("1 299,99", 1299.99), ("1\u00a0299\u00a0000", 1299000.0),
    ("1'299.50", 1299.5), ("1,00,000", 100000.0), ("1,234,567", 1234567.0),
    ("1,299", 1299.0), ("1.299", 1299.0), ("0,125", 0.125), ("1234.567", 1234.567), ("4.5 out of 5", 4.5), (".5", 0.5),
    ("-5", -5.0), ("−5 °C", -5.0), ("-$5.20", -5.2), ("$1,299", 1299.0),
    ("10-20", 10.0), ("SKU-5", 5.0), ("$10-$20", 10.0), ("5 10", 5.0), ("Price: 7.", 7.0),
    ("12.05.2024", None), ("none", None), (1.234, 1.234), (-3, -3.0),
])
def test_numbers(value, expected):
    parser = DefaultParser()
    assert parser.to_float(value) == expected
    assert parser.to_int(value) == (None if expected is None else int(expected))


def test_decimal_separator_can_be_given():
    parser = DefaultParser()
    assert parser.to_float("1,299", decimal=",") == 1.299
    assert parser.to_float("1.299", decimal=",") == 1299.0
    assert parser.to_float("9,99", decimal=".") is None
    assert parser.to_int("1.299", decimal=".") == 1
    with pytest.raises(ValueError, match="decimal"):
        parser.to_float("1", decimal=";")


@pytest.mark.parametrize("parse, expected", [
    ({"regex": r"id=(\d+)"}, "42"),
    ({"regex": r"\d+"}, "42"),
    ({"regex": {"pattern": r"(\w+)=(\d+)", "group": 2}}, "42"),
    ({"regex": "nope"}, None),
    ("single_line", "a b id=42"),
])
def test_text_functions(parse, expected):
    assert asyncio.run(run_steps(DefaultParser(), expand_parse_steps(parse), " a\n  b id=42 ")) == expected


@pytest.mark.parametrize("kwargs, expected", [({}, 4), ({"max_scrolls": 2}, 3)])
def test_scroll_to_bottom(kwargs, expected):
    html = """<!DOCTYPE html><div id="list"><p style="height: 2000px">1</p></div><script>
    addEventListener("scroll", () => {
        const list = document.querySelector("#list");
        if (list.children.length < 4 && innerHeight + scrollY >= document.documentElement.scrollHeight - 5)
            setTimeout(() => list.append(list.children[0].cloneNode(true)), 20);
    });</script>"""
    pipeline = Pipeline({
        "info": {"name": "t"},
        "setup": [{"action": "scroll_to_bottom", "kwargs": {"wait": 300, **kwargs}}],
        "fields": [text("items", "p", multiple=True)],
    })
    assert len(scrape(pipeline, html)["items"]) == expected
