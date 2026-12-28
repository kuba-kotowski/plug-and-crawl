from typing import Self
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from playwright.async_api import async_playwright, Playwright, Browser as PlaywrightBrowser, BrowserContext as PlaywrightBrowserContext

from .page import DefaultPage


class Browser:
    """Owns the Playwright lifecycle."""

    def __init__(self, page_class: type[DefaultPage] = DefaultPage, headless: bool = True, **context_settings) -> None:
        self.page_class = page_class
        self.headless = headless
        self.context_settings = context_settings
        self._playwright: Playwright | None = None
        self._browser: PlaywrightBrowser | None = None
        self._context: PlaywrightBrowserContext | None = None

    async def start(self) -> Self:
        self._playwright = await async_playwright().start()
        try:
            self._browser = await self._playwright.chromium.launch(headless=self.headless)
            self._context = await self._browser.new_context(**self.context_settings)
        except BaseException:
            await self.close()
            raise
        return self

    async def close(self) -> None:
        try:
            if self._browser:
                await self._browser.close()
        finally:
            if self._playwright:
                await self._playwright.stop()
            self._playwright = None
            self._browser = None
            self._context = None

    async def __aenter__(self) -> Self:
        return await self.start()

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def new_page(self, url: str | None = None) -> DefaultPage:
        page = self.page_class(await self._context.new_page())
        try:
            if url:
                await page.goto(url)
        except BaseException:
            await page.cleanup()
            raise
        return page

    @asynccontextmanager
    async def page(self, url: str | None = None) -> AsyncGenerator[DefaultPage]:
        page = await self.new_page(url)
        try:
            yield page
        finally:
            await page.cleanup()
