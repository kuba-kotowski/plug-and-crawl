from typing import Any, Literal, Protocol

from playwright.async_api import Locator


class PageInterface(Protocol):
    """What a pipeline (plug) needs from a page (crawl) to execute scraping."""

    async def locate(
        self, selector: str, root: Locator | None = None, multiple: bool = True,
        nth: int = 0, by: Literal["css", "xpath"] = "css",
        frame: str | None = None,
    ) -> list[Locator]: ...

    async def extract(
        self, selector: str, kind: str = "text", attr: str | None = None,
        root: Locator | None = None, multiple: bool = True, nth: int = 0,
        timeout: int = 1000, by: Literal["css", "xpath"] = "css",
        frame: str | None = None,
    ) -> Any: ...
