import asyncio
import inspect
from collections.abc import Callable
from functools import partial

from .crawl import Crawler, DefaultPage
from .plug import DefaultParser, PipelineManager
from .page_result import PageResult


class Scraper:
    """
    Main class of the package: runs pipelines on every url.

    - pipelines: one or many - template's path or dict
    - page_class: DefaultPage or its subclass with custom actions
    - parser_class: DefaultParser or its subclass with custom parsing functions, used by all pipelines
    - workers: how many urls are scraped at the same time
    - on_save(result): called for every url with any data
    - on_error(error, name, result): called for every error, `name` is the pipeline's name
      or "page" if the url didn't load
    - browser_settings: `headless` and settings of the playwright's context, e.g. `user_agent`

    Callbacks can be sync or async. If a callback raises, the whole run is stopped.
    """

    def __init__(
        self,
        pipelines,
        page_class: type[DefaultPage] = DefaultPage,
        parser_class: type[DefaultParser] = DefaultParser,
        workers: int = 2,
        on_save: Callable | None = None,
        on_error: Callable | None = None,
        **browser_settings,
    ) -> None:
        self.crawler = Crawler(page_class, workers, **browser_settings)
        self.parser = parser_class()
        self.pipelines = PipelineManager(pipelines)
        self.pipelines.check_actions(page_class)
        self.pipelines.check_parser(self.parser)
        self._on_save = on_save
        self._on_error = on_error

    async def run(self, urls: str | dict | list[str | dict]) -> list[PageResult]:
        """Urls, or dictionaries with 'url' and any other keys (returned in `result.input`)."""
        return await self.crawler.run(
            self._prepare_inputs(urls),
            scrape=partial(self.pipelines.run, parser=self.parser),
            on_result=self._finish,
        )

    def run_sync(self, urls: str | dict | list[str | dict]) -> list[PageResult]:
        """For scripts. Use `await run()` in notebooks and async code."""
        return asyncio.run(self.run(urls))

    @staticmethod
    def _prepare_inputs(urls) -> list[dict]:
        if isinstance(urls, (str, dict)):
            urls = [urls]
        inputs = [{"url": item} if isinstance(item, str) else dict(item) for item in urls]
        if any(not item.get("url") for item in inputs):
            raise ValueError("Every input must be a url or a dictionary with a 'url' key")
        return inputs

    async def _finish(self, result: PageResult) -> None:
        for name, error in result.errors.items():
            await self._call(self._on_error, error, name, result)
        if result.data:
            await self._call(self._on_save, result)

    @staticmethod
    async def _call(func: Callable | None, *args) -> None:
        if func is None:
            return
        outcome = func(*args)
        if inspect.isawaitable(outcome):
            await outcome
