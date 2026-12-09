"""Shadowing fixture - parameter shadows outer function."""
from .module_shadow import outer_func, inner_func


def package_level() -> str:
    return outer_func() + inner_func()