# Plug-and-crawl
Custom framework to make scraping setup easier: describe what to scrape in a YAML/JSON template, get structured output.

# Prerequisites
Python 3.11+. Install the package with its dependencies:
```
uv sync
```
or `pip install -e .`

Install the browser (Chromium):
```
uv run playwright install chromium
```
On Linux add `--with-deps` to install the system libraries it needs too.

# Getting started
### 1. Template
```yaml
info:
  name: Products

setup: # steps run before scraping
  - action: wait
    kwargs: { timeout: 1000 }

fields:
  - name: title
    find: { css: "h1" }
    read: { kind: text }
  - name: products
    options: { multiple: true, flat: true }
    find: { css: ".product" }
    read:
      fields:
        - name: id
          read: { attribute: "data-id" }
        - name: price
          find: { css: ".price" }
          read: { kind: text }
          parse: to_float
```
- `find`: where the element is (`css` or `xpath`), relative to the parent field. Add `frame` to look inside an iframe. Nested fields can skip it to read from the parent element.
- `read`: what to take from it: `text`, `html`, `attribute`, `constant` (own value) or nested `fields`.
- `options`: `multiple`, `flat`, `nth`, `required`, `default` etc.
- `parse`: how to convert the value, see [Custom parsing](#4-custom-parsing).

All options are described in [docs/template_structure.yaml](docs/template_structure.yaml), flattening in [docs/flat_list.md](docs/flat_list.md).

### 2. Run
```python
from plugandcrawl import Scraper

results = Scraper("products.yaml").run_sync("https://example.com")
```
In notebooks and async code use `await Scraper(...).run(urls)`.

All options:
```python
scraper = Scraper(
    ["products.yaml", "stats.yaml"],  # paths or dicts
    page_class=ShopPage,              # custom page actions
    parser_class=ShopParser,          # custom parsing functions
    workers=4,                        # urls scraped at the same time
    on_save=save,                     # save(result): for every url with any data
    on_error=log_error,               # log_error(error, name, result): for every error
    headless=False,                   # other arguments go to the browser: user_agent, extra_http_headers...
)
results = scraper.run_sync([{"url": "https://example.com", "id": 1}])
```
Every url is opened once, on its own page. Pipelines run on it one by one, so each can open a different tab in its `setup`.

### 3. Output
One result per url, in the order of the input: `url`, `input`, `data` and `errors`. Data and errors are stored under the pipeline's name, which has to be unique. `result.to_dict()`:
```json
{
  "url": "https://example.com",
  "input": {"url": "https://example.com", "id": 1},
  "data": {
    "Products": [
      {"title": "Shop", "_idx_products": 1, "id": "a1", "price": 9.99},
      {"title": "Shop", "_idx_products": 2, "id": "b2", "price": 19.5}
    ]
  },
  "errors": {"Stats": "Page.click: Timeout 1000ms exceeded."}
}
```
A failed pipeline or url doesn't stop the others. If the url didn't load, the error is stored as `page`. An exception raised in a callback stops the whole run.

### 4. Custom parsing
`parse: to_float` in the template calls the parser's method `to_float`. Built-in functions: `to_str`, `to_int`, `to_float`, `to_bool`, `to_date`, `to_datetime`, `to_json` (return `null` if the value can't be converted), `regex` (`null` if nothing matches), `single_line`, `replace`, `add_prefix`, `add_suffix`.

`to_int` and `to_float` take the first number in the text and understand `1,299.99`, `1.299,99`, `1 299,99` and `-5`. A single separator followed by three digits separates thousands, so `1,299` is 1299. If the site writes fractions this way, set the separator: `{ to_float: { decimal: "," } }`.
```yaml
parse: to_float                                      # one function
parse: { to_date: "%d.%m.%Y" }                       # with an argument (a list is one argument too)
parse: { regex: 'id=(\d+)' }                        # part of the text: the first group or the whole match
parse: { currency: { code: EUR, decimals: 2 } }   # with named arguments
parse: [single_line, { currency: EUR }]           # one after another
```

Add your own functions (sync or async) or override the built-in ones in a subclass:
```python
from plugandcrawl import DefaultParser

class ShopParser(DefaultParser):
    def currency(self, value, code, decimals=2):
        amount = self.to_float(value)
        return None if amount is None else f"{amount:.{decimals}f} {code}"

Scraper(["products.yaml", "stats.yaml"], parser_class=ShopParser)
```
- Methods have the same names in the parser and in the template, your own can be named in any way. Those starting with `_` can't be used in templates.
- The parser is shared by all pipelines of the scraper, and the class can be reused in others.
- With `multiple: true` every element is parsed separately. Missing values and `default` are not parsed, and a function returning `None` ends the chain.
- Unknown functions and wrong arguments are rejected before the browser starts. An exception raised in a function fails the pipeline and goes to `on_error`.

### 5. Custom page actions
Every public method of `DefaultPage` (`click`, `wait`, `scroll`, `scroll_to_bottom` for lists loaded while scrolling, `goto`) and playwright's `Page` can be used in `setup`. Unknown actions and wrong arguments are rejected before the browser starts. Add your own in a subclass:
```python
from plugandcrawl import DefaultPage

class ShopPage(DefaultPage):
    async def open_stats(self):
        await self.page.click("#stats")
        await self.page.wait_for_selector(".stats-table")
```
```yaml
setup:
  - action: open_stats
```
Complete examples: [custom page](docs/examples/amazon_product/run.py), [custom parser](docs/examples/flashscore_game/run.py).

### 6. Checking a template
Add 2-3 pages of the same type to the template. They are used only for testing, never for scraping:
```yaml
info:
  name: Products
  example_urls:
    - https://example.com/category/1
    - https://example.com/category/2
```
```
plugandcrawl validate products.yaml      # structure only, no browser
plugandcrawl test products.yaml          # matches of every field on example_urls
plugandcrawl test products.yaml <url>    # on another page
```
If the template uses your own functions or actions, add `--parser module:ShopParser` or `--page module:ShopPage` (importable from the current directory).

# Tests
```
uv run pytest
```
