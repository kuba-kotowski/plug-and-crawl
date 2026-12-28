import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from plugandcrawl.cli import main

HTML = """<script>1</script><ul>
<li class="p" data-id="1"><b>9.99</b></li><li class="p" data-id="2"><b>soon</b></li>
<li class="p" data-id="3"></li><li class="p" data-id="4"><b>5</b></li></ul>"""


@pytest.fixture
def url(tmp_path):
    path = tmp_path / "page.html"
    path.write_text(HTML)
    return path.as_uri()


@pytest.fixture
def template(tmp_path):
    def write(*fields, **extra):
        path = tmp_path / "t.json"
        block = {"name": "items", "options": {"multiple": True}, "find": {"css": "li"}, "read": {"fields": list(fields)}}
        path.write_text(json.dumps({"info": {"name": "t"}, "fields": [block], **extra}))
        return str(path)
    return write


def field(name, css, parse=None, **options):
    return {"name": name, "options": options, "find": {"css": css}, "read": {"kind": "text"}, "parse": parse}


def test_inspect(url, capsys):
    assert main(["inspect", url, "--keep", "2"]) == 0
    out = capsys.readouterr().out
    assert '<li class="p" data-id="2">' in out and "2 more similar" in out
    assert "script" not in out and 'data-id="3"' not in out


def test_validate(template, capsys):
    assert main(["validate", template(field("a", "b"))]) == 0
    assert main(["validate", template(setup=[{"action": "typo"}])]) == 2
    assert "typo" in capsys.readouterr().err


def test_optional_field_may_be_missing_in_some_elements(url, template, capsys):
    assert main(["test", template(field("price", "b")), url]) == 0
    assert "items.price: 3/4 matched, sample '9.99'" in capsys.readouterr().out


@pytest.mark.parametrize("bad, message", [
    (field("x", ".nope"), "0/4 matched"),
    (field("x", ".nope", default=1), "0/4 matched"),
    (field("x", "b", required=True), "3/4 matched"),
    (field("x", "b", parse="to_float"), "1 NOT CONVERTED"),
])
def test_problems_are_reported(url, template, capsys, bad, message):
    assert main(["test", template(bad), url]) == 1
    out = capsys.readouterr().out
    line = next(line for line in out.splitlines() if "items.x:" in line)
    assert line.startswith("  FAIL") and message in line


def test_template_without_fields_is_an_error(url, tmp_path, capsys):
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"info": {"name": "t"}}))
    assert main(["test", str(path), url]) == 2
    assert "no fields" in capsys.readouterr().err


@pytest.fixture
def missing_url():
    class NotFound(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(HTML.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), NotFound)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


def test_http_error_is_reported(url, missing_url, template, capsys):
    path = template(field("price", "b"))
    for command in (["test", path], ["inspect"]):
        assert main([*command, missing_url]) == 0
        assert "HTTP 404" in capsys.readouterr().err
        assert main([*command, url]) == 0
        assert capsys.readouterr().err == ""


def test_version_and_help(capsys):
    for option, text in (("--version", "plugandcrawl "), ("--help", "Exit codes")):
        with pytest.raises(SystemExit) as e:
            main([option])
        assert e.value.code == 0
        assert text in capsys.readouterr().out


def test_example_urls_are_used_by_default(url, template, capsys):
    info = {"name": "t", "example_urls": [url]}
    path = template(field("price", "b"), info=info)
    assert main(["test", path]) == 0
    assert url in capsys.readouterr().out

    assert main(["test", path, f"{url}?other"]) == 0  # given urls replace the examples
    assert capsys.readouterr().out.splitlines()[0] == f"{url}?other"

    assert main(["test", template(field("price", "b"))]) == 2
    assert "example_urls" in capsys.readouterr().err


CUSTOM = """
from plugandcrawl import DefaultPage, DefaultParser

class Page(DefaultPage):
    async def add_item(self):
        await self.page.evaluate("document.querySelector('ul').innerHTML += '<li><b>7</b></li>'")

class Parser(DefaultParser):
    def strict(self, value):
        return float(value)
"""


def test_custom_classes(url, template, tmp_path, monkeypatch, capsys):
    (tmp_path / "custom_classes.py").write_text(CUSTOM)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.path", list(sys.path))
    path = template(field("price", "b", parse="strict"), field("all", "b"), setup=[{"action": "add_item"}])
    classes = ["--parser", "custom_classes:Parser", "--page", "custom_classes:Page"]

    assert main(["validate", path]) == 2
    assert main(["validate", path, *classes]) == 0
    assert main(["validate", path, "--parser", "custom_classes:Page"]) == 2
    assert "not a subclass of DefaultParser" in capsys.readouterr().err

    assert main(["test", path, url, *classes]) == 1
    out = capsys.readouterr().out
    assert "items.price: 4/5 matched" in out and "1 NOT CONVERTED: parse function 'strict' failed" in out
    assert "items.all: 4/5 matched" in out  # error of one field doesn't hide the others
