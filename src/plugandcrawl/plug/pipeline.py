from pathlib import Path
from typing import Any, Union

from playwright.async_api import Locator

from ..interfaces import PageInterface
from .flatten import flatten_output
from .parser import DefaultParser, run_steps
from .template import (
    FieldFindCss,
    FieldFindXPath,
    FieldReadConstant,
    FieldReadFields,
    FieldReadHtml,
    FieldReadText,
    SetupAction,
    Template,
    TemplateField,
    load_template,
)

def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, list) and not value)


class Pipeline:
    """
    Extracting fields defined in the template from the page.
    Template: path to a JSON / YAML file or a dictionary, validated immediately.
    """

    def __init__(self, template: str | Path | dict) -> None:
        self.template: Template = load_template(template)

    @property
    def name(self) -> str:
        return self.template.info.name

    # Run

    async def run(self, page: PageInterface, parser: DefaultParser | None = None) -> Union[dict, list]:
        """Prepare page, scrape & parse fields, flatten. Page must be already opened."""
        parser = parser or DefaultParser()

        await self.run_setup(page, self.template.setup)

        page_output = await self.scrape_fields(page, self.template.fields, parser)
        output = flatten_output(self.template, page_output)

        # template with a flat field at the root level always returns rows, also when nothing was matched
        if isinstance(output, dict) and any(field.options.flat for field in self.template.fields):
            return [output] if output else []
        return output

    async def run_setup(self, page: PageInterface, actions: list[SetupAction]) -> None:
        """Custom page preparation - clicking, scrolling etc."""
        for action in actions:
            func = getattr(page, action.action, None)
            if not callable(func):
                raise ValueError(f"Unknown page action '{action.action}'")
            await func(**action.kwargs)

    # Find, read and process fields

    async def scrape_fields(
        self, page: PageInterface, fields: list[TemplateField], parser: DefaultParser, root: Locator | None = None
    ) -> dict:
        result = {}
        for field in fields:
            result[field.name] = await self.scrape_field(page, field, parser, root)
        return result

    async def scrape_field(
        self, page: PageInterface, field: TemplateField, parser: DefaultParser, root: Locator | None = None
    ):
        read, options = field.read, field.options

        if isinstance(read, FieldReadConstant):
            value = read.value
        elif isinstance(read, FieldReadFields):
            value = await self._scrape_nested(page, field, parser, root)
        else:
            value = await self._scrape_leaf(page, field, root)

        if _is_missing(value):
            if options.required:
                raise ValueError(f"Required field '{field.name}' not found")
            if options.default is not None:
                return options.default
            return value

        try:
            return await run_steps(parser, field.parse, value, multiple=options.multiple)
        except Exception as e:
            raise ValueError(f"Field '{field.name}': {e}") from e

    @staticmethod
    def _get_selector(field: TemplateField) -> dict:
        """Arguments of page.locate/extract describing where the element is."""
        if isinstance(field.find, FieldFindXPath):
            return {"selector": field.find.xpath, "by": "xpath", "frame": field.find.frame}
        if isinstance(field.find, FieldFindCss):
            return {"selector": field.find.css, "by": "css", "frame": field.find.frame}
        return {"selector": ""}

    async def _scrape_nested(
        self, page: PageInterface, field: TemplateField, parser: DefaultParser, root: Locator | None
    ):
        read: FieldReadFields = field.read
        options = field.options
        roots = await page.locate(
            **self._get_selector(field), root=root, multiple=options.multiple, nth=options.nth
        )

        items = [await self.scrape_fields(page, read.fields, parser, root=r) for r in roots]

        if options.multiple:
            return items
        return items[0] if items else None

    async def _scrape_leaf(self, page: PageInterface, field: TemplateField, root: Locator | None):
        read = field.read
        kind = "html" if isinstance(read, FieldReadHtml) else "text" if isinstance(read, FieldReadText) else "attribute"

        return await page.extract(
            **self._get_selector(field),
            kind=kind,
            attr=getattr(read, "attribute", None),
            root=root,
            multiple=field.options.multiple,
            nth=field.options.nth,
        )
