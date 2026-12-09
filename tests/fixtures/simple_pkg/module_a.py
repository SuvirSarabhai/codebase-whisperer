"""Module A - basic functions and calls."""

def func_a() -> str:
    """Function A - returns a string."""
    return "a"


def func_a_helper() -> str:
    """Helper for func_a."""
    return "_helper"


def func_a_caller() -> str:
    """Calls func_a and func_a_helper."""
    return func_a() + func_a_helper()


class ClassA:
    """Class A with methods."""

    def method_a(self) -> str:
        """Method A."""
        return "A"

    def method_a_caller(self) -> str:
        """Calls method_a."""
        return self.method_a()