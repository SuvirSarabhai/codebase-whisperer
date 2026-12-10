"""Module B - classes and cross-module calls."""
from .module_a import ClassA, func_a


class ClassB:
    """Class B with methods calling Module A."""

    def method_b(self) -> str:
        """Method B."""
        return "B"

    def method_b_calls_a(self) -> str:
        """Calls func_a from module_a."""
        return func_a()

    def method_b_uses_class_a(self) -> str:
        """Instantiates and uses ClassA."""
        return ClassA().method_a()


def standalone_b() -> str:
    """Standalone function in module_b."""
    return "standalone_b"