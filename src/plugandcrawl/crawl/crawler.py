import asyncio
from collections.abc import Awaitable, Callable

from ..page_result import PageResult
from .browser import Browser
from .page import DefaultPage


class Crawler:
    """Many urls in one browser, each on its own page. It doesn't know what is scraped."""

    def __init__(self, page_class=DefaultPage, workers: int = 2, **browser_settings) -> None:
        if workers < 1:
            raise ValueError("'workers' must be at least 1")
        self.workers = workers
        self.browser_settings = {"page_class": page_class, **browser_settings}

    async def run(
        self,
        inputs: list[dict],
        scrape: Callable[[DefaultPage], Awaitable[tuple[dict, dict]]],
        on_result: Callable[[PageResult], Awaitable[None]],
    ) -> list[PageResult]:
        """
        - scrape: gets an opened page, returns (data, errors)
        - on_result: called as soon as a url is finished. If it raises, the whole run is stopped.
        Results are in the order of `inputs`.
        """
        limit = asyncio.Semaphore(self.workers)  # max number of opened pages

        async with Browser(**self.browser_settings) as browser:

            async def scrape_item(item: dict) -> PageResult:
                async with limit:
                    result = PageResult(url=item["url"], input=item)
                    try:
                        async with browser.page(item["url"]) as page:
                            result.data, result.errors = await scrape(page)
                    except Exception as e:
                        result.errors["page"] = e
                    await on_result(result)
                    return result

            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(scrape_item(item)) for item in inputs]

        return [task.result() for task in tasks]
