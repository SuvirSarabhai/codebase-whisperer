"""Shadowing fixture - parameter shadows outer function."""
from .module_shadow import inner_func, outer_func


def package_level() -> str:
    return outer_func() + inner_func()