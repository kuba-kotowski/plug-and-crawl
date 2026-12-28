from ..interfaces import PageInterface
from .checks import check_arguments
from .parser import DefaultParser, check_steps
from .pipeline import Pipeline
from .template import iter_fields


class PipelineManager:
    """
    Handles pipelines executions, outputs and errors.
    Validates pipelines towards page_class and parser.
    """

    def __init__(self, pipelines) -> None:
        """
        Pipelines can be provided as list/single value of path or dict
        """
        if not isinstance(pipelines, (list, tuple)):
            pipelines = [pipelines]
        if not pipelines:
            raise ValueError("At least one pipeline is required")

        # template (file path or dict) becomes a pipeline
        self.pipelines = [Pipeline(p) for p in pipelines]

        # names are used as keys of the output
        names = [pipeline.name for pipeline in self.pipelines]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"Pipeline names must be unique, duplicated: {duplicates}")

    def check_actions(self, page_class: type[PageInterface]) -> None:
        """Every action used in `setup` must exist on the page and accept the given arguments."""
        for pipeline in self.pipelines:
            for step in pipeline.template.setup:
                action = page_class.get_action(step.action)
                if action is None:
                    raise ValueError(f"{pipeline.name}: unknown page action '{step.action}'")
                try:
                    check_arguments(action, **step.kwargs)
                except ValueError as e:
                    raise ValueError(f"{pipeline.name}: wrong arguments of the page action '{step.action}': {e}") from e

    def check_parser(self, parser: DefaultParser) -> None:
        """Every function used as `parse` must exist in the parser and accept the given arguments."""
        for pipeline in self.pipelines:
            for field in iter_fields(pipeline.template.fields):
                try:
                    check_steps(parser, field.parse)
                except ValueError as e:
                    raise ValueError(f"{pipeline.name}: field '{field.name}': {e}") from e

    async def run(self, page: PageInterface, parser: DefaultParser) -> tuple[dict, dict]:
        """
        Run pipelines one by one, as they share the same page.
        A failed pipeline doesn't stop the next ones. 
        Returns (data, errors), both by pipeline's name.
        """
        data, errors = {}, {}
        for pipeline in self.pipelines:
            try:
                data[pipeline.name] = await pipeline.run(page, parser=parser)
            except Exception as e:
                errors[pipeline.name] = e
        return data, errors
