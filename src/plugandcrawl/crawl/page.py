import asyncio
import inspect
from collections.abc import Callable
from functools import partial
from typing import Literal

from playwright.async_api import Error, Locator, Page as PlaywrightPage, TimeoutError as PlaywrightTimeoutError


class DefaultPage:
    def __init__(self, page: PlaywrightPage) -> None:
        self.page = page

    def __getattr__(self, name):
        # Delegate attribute access to the Page instance
        return getattr(self.page, name)

    async def cleanup(self):
        await self.page.close()

    @classmethod
    def get_action(cls, name: str) -> Callable | None:
        """
        Function used as an action in the template: own public method or playwright's one, None if there isn't any.
        Only to check it before a page is opened: it accepts the same arguments, but can't be called.
        """
        if name.startswith("_"):
            return None
        for owner in (cls, PlaywrightPage):
            func = getattr(owner, name, None)
            if callable(func):
                has_self = not isinstance(inspect.getattr_static(owner, name), (staticmethod, classmethod))
                return partial(func, None) if has_self else func
        return None

    # Predefined most-commonly used actions

    async def click(self, selector: str, required: bool=True, timeout: int=1000):
        """Use required=False for elements that may not be there, e.g. a cookie banner"""
        try:
            await self.page.click(selector, timeout=timeout)
        except Error:
            if required:
                raise
    
    async def wait(self, timeout: int=1000):
        await self.page.wait_for_timeout(timeout)

    async def scroll(self, x: int, y: int):
        await self.page.mouse.wheel(x, y)

    async def scroll_to_bottom(self, max_scrolls: int=20, wait: int=1000):
        """
        For lists loaded while scrolling: scroll until the page stops growing, at most `max_scrolls` times.
        `wait`: ms for the new content to load after each scroll
        """
        get_height = "() => (document.scrollingElement || document.body).scrollHeight"
        height = await self.page.evaluate(get_height)
        for _ in range(max_scrolls):
            await self.page.evaluate("y => window.scrollTo({ top: y, behavior: 'instant' })", height)
            await self.page.wait_for_timeout(wait)
            previous, height = height, await self.page.evaluate(get_height)
            if height <= previous:
                break

    async def goto(self, url: str, idle_timeout: int=5000):
        """Open the url and give its scripts up to `idle_timeout` ms to finish loading data"""
        await self.page.goto(url)
        try:
            await self.page.wait_for_load_state("networkidle", timeout=idle_timeout)
        except PlaywrightTimeoutError:
            pass  # some pages never stop sending requests
    
    # Locate elements and extract data

    async def locate(
        self,
        selector: str,
        root: Locator | None = None,
        multiple: bool = True,
        nth: int = 0,
        by: Literal["css", "xpath"] = "css",
        frame: str | None = None,
    ) -> list[Locator]:
        """
        Locators matched by the selector, CSS by default or XPath when `by="xpath"`.
        - empty selector: the element is the root itself
        - multiple: all matches, otherwise only the `nth` one (empty list if it doesn't exist)
        - frame: selector of the iframe to search in, it must match a single iframe
        """
        if not selector:
            if root is None:
                raise ValueError("'selector' is required when there is no root element")
            return [root]

        base = root if root is not None else self.page
        if frame:
            base = base.frame_locator(frame)
        locator = base.locator(f"xpath={selector}" if by == "xpath" else selector)
        count = await locator.count()  # doesn't wait - missing elements cost nothing
        
        if multiple:
            return [locator.nth(i) for i in range(count)]
        return [locator.nth(nth)] if count > nth else []

    @staticmethod
    async def read(locator: Locator, kind: str = "text", attr: str | None = None, timeout: int = 1000):
        """Read a value from a single element. kind: 'text' | 'html' | 'attribute'. None when unavailable."""
        try:
            if kind == "html":
                return await locator.inner_html(timeout=timeout)
            if kind == "text" or attr == "text":
                text = await locator.text_content(timeout=timeout)
                return text.strip() if isinstance(text, str) else text
            return await locator.get_attribute(attr, timeout=timeout)
        except Exception:
            return None

    async def extract(
        self,
        selector: str,
        kind: str = "text",
        attr: str | None = None,
        root: Locator | None = None,
        multiple: bool = True,
        nth: int = 0,
        timeout: int = 1000,
        by: Literal["css", "xpath"] = "css",
        frame: str | None = None,
    ):
        """
        Value(s) of the elements matched by `selector`: a list when `multiple`, otherwise a single value.
        Without a selector the value is read from `root` itself, so it is always a single value.
        """
        locators = await self.locate(selector, root=root, multiple=multiple, nth=nth, by=by, frame=frame)
        values = await asyncio.gather(*[self.read(loc, kind, attr, timeout) for loc in locators])

        if multiple and selector:
            return list(values)
        return values[0] if values else None
