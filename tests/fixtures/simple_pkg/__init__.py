"""Simple package for basic import/call/contains testing."""
from .module_a import func_a
from .module_b import ClassB


def package_func() -> str:
    """Package-level function."""
    return func_a() + ClassB().method_b()


__all__ = ["ClassB", "func_a", "package_func"]