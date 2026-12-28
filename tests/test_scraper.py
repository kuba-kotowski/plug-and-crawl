import asyncio
import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from plugandcrawl import DefaultPage, DefaultParser, Scraper

TITLE = {
    "info": {"name": "Title"},
    "fields": [{"name": "title", "find": {"css": "h1"}, "read": {"kind": "text"}}],
}
ROWS = {
    "info": {"name": "Rows"},
    "fields": [{
        "name": "items",
        "options": {"multiple": True, "flat": True},
        "find": {"css": "li"},
        "read": {"fields": [{"name": "value", "read": {"kind": "text"}}]},
    }],
}
BROKEN = {
    "info": {"name": "Broken"},
    "fields": [{"name": "a", "options": {"required": True}, "find": {"css": "nope"}, "read": {"kind": "text"}}],
}


def parsed_title(function):
    return {**TITLE, "fields": [{**TITLE["fields"][0], "parse": function}]}


@pytest.fixture
def server():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, dict(self.headers)))
            items = "" if self.path == "/empty" else "<li>1</li><li>2</li>"
            if self.path == "/slow":
                time.sleep(0.5)
            if self.path == "/polling":
                items = "<script>setInterval(() => fetch('/x'), 100)</script>"
            if self.path == "/tabs":
                items = """<a id="stats" onclick="document.querySelector('p').innerHTML = '<li>7</li>'">Stats</a><p></p>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"<h1>Hi</h1>{items}".encode())

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", requests
    httpd.shutdown()
    httpd.server_close()


BAD_URL = "http://127.0.0.1:1/"


def test_simplest_use(server):
    url, _ = server
    [result] = Scraper(TITLE).run_sync(url)
    assert (result.url, result.data, result.errors) == (url, {"Title": {"title": "Hi"}}, {})


def test_results_are_grouped_by_pipeline_in_input_order(server):
    url, _ = server
    saved = []
    scraper = Scraper([TITLE, ROWS], workers=3, on_save=lambda result: saved.append(result.url))
    results = scraper.run_sync([f"{url}/slow", {"url": f"{url}/empty", "id": 1}])

    assert [r.data for r in results] == [
        {"Title": {"title": "Hi"}, "Rows": [{"_idx_items": 1, "value": "1"}, {"_idx_items": 2, "value": "2"}]},
        {"Title": {"title": "Hi"}, "Rows": []},
    ]
    assert results[1].input == {"url": f"{url}/empty", "id": 1}
    assert saved == [f"{url}/empty", f"{url}/slow"]  # saved as soon as finished


def test_runs_are_independent(server):
    url, _ = server
    scraper = Scraper(TITLE)
    assert len(scraper.run_sync(url)) == len(scraper.run_sync(url)) == 1


def test_custom_page_and_parser_with_one_page_load(server):
    url, requests = server

    class TabsPage(DefaultPage):
        async def open_stats(self):
            await self.page.click("#stats")

    class Parser(DefaultParser):
        def upper(self, value):
            return value.upper()

    stats = {**ROWS, "setup": [{"action": "open_stats"}]}
    [result] = Scraper(
        [parsed_title("upper"), stats], page_class=TabsPage, parser_class=Parser
    ).run_sync(f"{url}/tabs")
    assert result.data == {"Title": {"title": "HI"}, "Rows": [{"_idx_items": 1, "value": "7"}]}
    assert [path for path, _ in requests].count("/tabs") == 1


def test_errors_do_not_stop_other_pipelines_and_urls(server):
    url, _ = server
    saved, errors = [], []

    async def on_save(result):  # async callbacks are supported too
        saved.append(result.url)

    results = Scraper(
        [BROKEN, TITLE], on_save=on_save, on_error=lambda error, name, result: errors.append((result.url, name, error)),
    ).run_sync([BAD_URL, url])

    assert [list(r.errors) for r in results] == [["page"], ["Broken"]]
    assert [r.data for r in results] == [{}, {"Title": {"title": "Hi"}}]
    assert saved == [url]  # nothing to save for the url that didn't load
    assert sorted((u, name) for u, name, _ in errors) == sorted([(BAD_URL, "page"), (url, "Broken")])
    assert isinstance(results[1].errors["Broken"], ValueError)
    assert json.loads(json.dumps(results[1].to_dict()))["errors"] == {"Broken": "Required field 'a' not found"}


def test_parser_errors_are_reported(server):
    url, _ = server

    class Parser(DefaultParser):
        def broken(self, value):
            raise KeyError("oops")

    [result] = Scraper([parsed_title("broken"), ROWS], parser_class=Parser).run_sync(url)
    assert list(result.data) == ["Rows"]
    assert "Field 'title': parse function 'broken' failed" in str(result.errors["Title"])


def test_failing_callback_stops_the_run(server):
    url, requests = server

    def on_save(result):
        raise RuntimeError("disk full")

    with pytest.raises(ExceptionGroup) as error:
        Scraper(TITLE, workers=1, on_save=on_save).run_sync([f"{url}/a", f"{url}/b", f"{url}/c"])
    assert error.group_contains(RuntimeError, match="disk full")
    assert "/c" not in [path for path, _ in requests]


def test_page_that_never_stops_loading(server):
    url, _ = server

    class Page(DefaultPage):
        async def goto(self, url):
            await super().goto(url, idle_timeout=700)

    [result] = Scraper(TITLE, page_class=Page).run_sync(f"{url}/polling")
    assert (result.data, result.errors) == ({"Title": {"title": "Hi"}}, {})


def test_browser_settings_are_used_and_arguments_not_modified(server):
    url, requests = server
    inputs = [{"url": f"{url}/", "id": 1}]
    headers = {"X-Test": "yes"}
    before = copy.deepcopy((inputs, headers))

    Scraper(TITLE, user_agent="agent", extra_http_headers=headers).run_sync(inputs)

    sent = {k.lower(): v for k, v in requests[0][1].items()}
    assert (sent["x-test"], sent["user-agent"]) == ("yes", "agent")
    assert (inputs, headers) == before


@pytest.mark.parametrize("pipelines, options, message", [
    ([TITLE, TITLE], {}, "unique"),
    ([], {}, "At least one"),
    ({**TITLE, "setup": [{"action": "typo"}]}, {}, "unknown page action 'typo'"),
    ({**TITLE, "setup": [{"action": "_private"}]}, {}, "unknown page action '_private'"),
    ({**TITLE, "setup": [{"action": "wait", "kwargs": {"timeot": 1}}]}, {}, "wrong arguments of the page action 'wait'"),
    ({**TITLE, "setup": [{"action": "screenshot", "kwargs": {"pth": "a"}}]}, {}, "page action 'screenshot'"),  # playwright's
    ({**TITLE, "setup": [{"action": "click"}]}, {}, "missing a required argument: 'selector'"),
    (parsed_title("typo"), {}, "unknown parse function 'typo'"),
    (parsed_title("__init__"), {}, "unknown parse function '__init__'"),
    (parsed_title(["to_str", {"to_date": {"format": "%Y"}}]), {}, "wrong arguments of the parse function 'to_date'"),
    ({**ROWS, "fields": [{**ROWS["fields"][0], "read": {"fields": [{"name": "v", "read": {"kind": "text"}, "parse": "typo"}]}}]},
     {}, "field 'v'"),
    (TITLE, {"workers": 0}, "workers"),
])
def test_wrong_setup_is_rejected_before_the_browser_starts(pipelines, options, message):
    with pytest.raises(ValueError, match=message):
        Scraper(pipelines, **options)


def test_input_without_url_is_rejected():
    with pytest.raises(ValueError, match="url"):
        Scraper(TITLE).run_sync([{"id": 1}])
