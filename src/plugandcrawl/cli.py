"""
Tools for writing and checking scraping templates:

    plugandcrawl inspect <url>                    rendered HTML, shortened
    plugandcrawl validate <template>              check the structure, no browser
    plugandcrawl test <template> [<url>...]       how many times each field was matched,
                                                  by default on `example_urls` of the template

Templates with custom functions or actions need `--parser module:Class` or `--page module:Class`,
importable from the current directory.

Exit codes: 0 - ok, 1 - something doesn't match or a page failed, 2 - error.
"""
import argparse
import asyncio
import importlib
import os
import sys
from importlib.metadata import PackageNotFoundError, version

from .crawl import Browser, DefaultPage
from .plug import DefaultParser, Pipeline, PipelineManager
from .plug.template import FieldReadConstant, FieldReadFields, TemplateField
from .plug.parser import run_steps

# Indented outline of the DOM. Runs of similar siblings (same tag and class) are cut to `keep` elements.
_OUTLINE_JS = """
([selector, keep]) => {
    const SKIP = new Set(["SCRIPT", "STYLE", "SVG", "NOSCRIPT", "LINK", "META", "TEMPLATE"]);
    const short = (text, max) => text.length > max ? text.slice(0, max) + "…" : text;
    const signature = el => el.tagName + "|" + (el.getAttribute("class") || "");
    const lines = [];

    const visit = (el, depth) => {
        const pad = "  ".repeat(depth), tag = el.tagName.toLowerCase();
        const attrs = [...el.attributes]
            .filter(a => a.name !== "style" && !a.name.startsWith("on"))
            .map(a => ` ${a.name}="${short(a.value, 120)}"`).join("");
        const text = [...el.childNodes].filter(n => n.nodeType === Node.TEXT_NODE)
            .map(n => n.textContent.trim()).filter(Boolean).join(" ");
        lines.push(`${pad}<${tag}${attrs}>${short(text, 100)}`);

        let previous = null, run = 0, hidden = 0;
        const flush = () => {
            if (hidden) lines.push(`${pad}  <!-- ${hidden} more similar -->`);
            hidden = 0;
        };
        for (const child of el.children) {
            if (SKIP.has(child.tagName.toUpperCase())) continue;
            const current = signature(child);
            if (current !== previous) { flush(); run = 0; previous = current; }
            if (++run > keep) hidden++; else visit(child, depth + 1);
        }
        flush();
    };

    const roots = [...document.querySelectorAll(selector)];
    roots.slice(0, keep).forEach(root => visit(root, 0));
    if (roots.length > keep) lines.push(`<!-- ${roots.length - keep} more matches of the selector -->`);
    return lines.join("\\n");
}
"""


def _version() -> str:
    try:
        return version("plugandcrawl")
    except PackageNotFoundError:
        return "unknown"


async def _warn_http_error(page: DefaultPage, url: str) -> None:
    """Fields can match on an error page too. Only a warning, as `setup` may get past it (e.g. a captcha)."""
    status = await page.evaluate("() => performance.getEntriesByType('navigation')[0]?.responseStatus")
    if status and status >= 400:
        print(f"warning: HTTP {status} from {url}", file=sys.stderr)


def _import_class(path: str | None, default: type) -> type:
    """Class from `module:Class`, the module is searched in the current directory too."""
    if path is None:
        return default
    module, _, name = path.partition(":")
    if not module or not name:
        raise ValueError(f"expected 'module:Class', got '{path}'")
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    cls = getattr(importlib.import_module(module), name, None)
    if not (isinstance(cls, type) and issubclass(cls, default)):
        raise ValueError(f"'{path}' is not a subclass of {default.__name__}")
    return cls


def _load(path: str, args) -> tuple[Pipeline, type[DefaultPage], DefaultParser]:
    page_class = _import_class(args.page, DefaultPage)
    parser = _import_class(args.parser, DefaultParser)()
    manager = PipelineManager(path)
    manager.check_actions(page_class)
    manager.check_parser(parser)
    return manager.pipelines[0], page_class, parser


def _relax(field: TemplateField) -> TemplateField:
    """Without options that stop scraping or hide a missing value, so every field can be counted."""
    options = field.options.model_copy(update={"required": False, "default": None})
    read = field.read
    if isinstance(read, FieldReadFields):
        read = read.model_copy(update={"fields": [_relax(f) for f in read.fields]})
    return field.model_copy(update={"options": options, "read": read, "parse": []})


def _short(value, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _status(good: bool) -> str:
    return "ok  " if good else "FAIL"


async def _report(fields: list[TemplateField], nodes: list[dict], parser: DefaultParser, prefix: str = "") -> bool:
    """Print a line per field, return whether all of them are fine. `nodes`: scraped parents of the fields."""
    ok = True
    for field in fields:
        path = prefix + field.name
        if isinstance(field.read, FieldReadConstant):
            print(f"  ok    {path}: constant")
            continue

        found = [node[field.name] for node in nodes if node[field.name] not in (None, [])]
        hits = f"{len(found)}/{len(nodes)}"
        good = bool(found) and not (field.options.required and len(found) < len(nodes))

        if isinstance(field.read, FieldReadFields):
            children = [c for value in found for c in (value if field.options.multiple else [value])]
            print(f"  {_status(good)}  {path}: {hits} matched, {len(children)} element(s)")
            if children:
                good = await _report(field.read.fields, children, parser, f"{path}.") and good
            else:
                print(f"        {path}.*: skipped, no parent element")
        else:
            line = f"{path}: {hits} matched"
            if found:
                line += f", sample {_short(found[0])}"
            if found and field.parse:
                converted, error = [], None
                for value in found:
                    try:
                        converted.append(await run_steps(parser, field.parse, value, field.options.multiple))
                    except Exception as e:  # raised by a custom function, check the other fields too
                        converted.append(None)
                        error = error or e
                line += f" -> {_short(converted[0])} ({', '.join(step.name for step in field.parse)})"
                failed = sum(v is None or (isinstance(v, list) and None in v) for v in converted)
                if failed:
                    line += f", {failed} NOT CONVERTED" + (f": {error}" if error else "")
                    good = False
            print(f"  {_status(good)}  {line}")
        ok = ok and good
    return ok


async def _inspect(args) -> int:
    setup, page_class = None, _import_class(args.page, DefaultPage)
    if args.setup:
        setup, page_class, _ = _load(args.setup, args)
    async with Browser(page_class, headless=not args.headed) as browser, browser.page(args.url) as page:
        await _warn_http_error(page, args.url)
        if setup:
            await setup.run_setup(page, setup.template.setup)
        outline = await page.evaluate(_OUTLINE_JS, [args.selector, args.keep])
    if not outline:
        print(f"Nothing matches '{args.selector}'", file=sys.stderr)
        return 1
    print(outline[:args.max_chars])
    if len(outline) > args.max_chars:
        print(f"... cut at {args.max_chars} of {len(outline)} characters, use --selector or --max-chars")
    return 0


async def _validate(args) -> int:
    pipeline, _, _ = _load(args.template, args)
    print(f"ok: {pipeline.name}")
    return 0


async def _test(args) -> int:
    pipeline, page_class, parser = _load(args.template, args)
    fields = pipeline.template.fields
    if not fields:
        raise ValueError("no fields to test in the template")
    urls = args.urls or pipeline.template.info.example_urls
    if not urls:
        raise ValueError("no url to test: pass it as an argument or add 'example_urls' to 'info' in the template")
    ok = True
    async with Browser(page_class, headless=not args.headed) as browser:
        for url in urls:
            print(url)
            try:
                async with browser.page(url) as page:
                    await _warn_http_error(page, url)
                    await pipeline.run_setup(page, pipeline.template.setup)
                    data = await pipeline.scrape_fields(page, [_relax(f) for f in fields], parser)
            except Exception as e:  # check the other urls too
                print(f"  FAIL  page or setup: {e}")
                ok = False
                continue
            ok = await _report(fields, [data], parser) and ok
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="plugandcrawl", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    commands = parser.add_subparsers(required=True, metavar="command")

    inspect = commands.add_parser("inspect", help="print shortened HTML of the rendered page")
    inspect.add_argument("url")
    inspect.add_argument("--selector", default="body", help="css of the part to print")
    inspect.add_argument("--setup", metavar="TEMPLATE", help="run setup of this template first")
    inspect.add_argument("--keep", type=int, default=3, help="how many similar siblings to print")
    inspect.add_argument("--max-chars", type=int, default=30000)
    inspect.add_argument("--headed", action="store_true")
    inspect.set_defaults(func=_inspect)

    validate = commands.add_parser("validate", help="check the template without a browser")
    validate.add_argument("template")
    validate.set_defaults(func=_validate)

    test = commands.add_parser("test", help="count matches of every field")
    test.add_argument("template")
    test.add_argument("urls", nargs="*", metavar="url", help="default: example_urls of the template")
    test.add_argument("--headed", action="store_true")
    test.set_defaults(func=_test)

    for command in (inspect, validate, test):
        command.add_argument("--parser", metavar="MODULE:CLASS", help="custom parser class")
        command.add_argument("--page", metavar="MODULE:CLASS", help="custom page class")

    args = parser.parse_args(argv)
    try:
        return asyncio.run(args.func(args))
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
