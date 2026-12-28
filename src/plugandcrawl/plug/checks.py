import inspect
from collections.abc import Callable


def check_arguments(func: Callable, *args, **kwargs) -> None:
    """Raise ValueError if the function can't be called with the arguments. It isn't called."""
    try:
        signature = inspect.signature(func)
    except ValueError:  # some functions written in C don't have it
        return
    try:
        signature.bind(*args, **kwargs)
    except TypeError as e:
        raise ValueError(str(e)) from e
