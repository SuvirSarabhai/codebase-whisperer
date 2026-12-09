# Supported Syntax Specification (MVP)

This document defines exactly which Python syntax patterns the MVP resolver handles.
All other patterns produce `UNRESOLVED` edges with a documented `reason`.

---

## Resolved Patterns (Confirmed Findings Eligible)

### Imports
| Pattern | Example | Edge Kind | Resolution |
|---------|---------|-----------|------------|
| Simple import | `import module` | IMPORTS | RESOLVED |
| From import | `from module import name` | IMPORTS | RESOLVED |
| Aliased import | `from module import name as alias` | IMPORTS | RESOLVED |
| Module alias | `import module as alias` | IMPORTS | RESOLVED |

**Conditions:** Target module must be internal (same repo), uniquely identifiable, and not shadowed.

### Definitions (CONTAINS edges always resolved)
| Pattern | Example | Node Kind |
|---------|---------|-----------|
| Module | `package/module.py` | MODULE |
| Class | `class MyClass:` | CLASS |
| Function | `def func():` | FUNCTION |
| Method | `def method(self):` | METHOD |
| Async variants | `async def func():` | FUNCTION/METHOD |

### Calls (CALLS edges)
| Pattern | Example | Resolution | Conditions |
|---------|---------|------------|------------|
| Direct function call | `func()` | RESOLVED | Unique `func` in scope |
| Method call on `self` | `self.method()` | RESOLVED | Unique in class hierarchy |
| Module-qualified call | `module.func()` | RESOLVED | Unique `func` in `module` |
| Aliased module call | `alias.func()` | RESOLVED | Alias resolves uniquely |

### Inheritance (INHERITS edges)
| Pattern | Example | Resolution | Conditions |
|---------|---------|------------|------------|
| Single direct base | `class Child(Parent):` | RESOLVED | `Parent` uniquely resolved |
| Multiple bases | `class Child(A, B):` | RESOLVED | Each base uniquely resolved |

---

## Unresolved Patterns (Never Confirmed Findings)

| Pattern | Example | Reason | Edge Kind |
|---------|---------|--------|-----------|
| Star import | `from module import *` | Ambiguous namespace | IMPORTS |
| Dynamic import | `__import__(name)` | Runtime value | IMPORTS |
| Dynamic call | `getattr(obj, name)()` | Runtime value | CALLS |
| Call via variable | `func_var()` | Unknown target | CALLS |
| Keyword unpacking | `func(**kwargs)` | Unknown keys | CALLS |
| Positional unpacking | `func(*args)` | Unknown arity | CALLS |
| Shadowed name | `def func(func): func()` | Parameter wins | CALLS |
| Ambiguous definition | Two `func` in scope | Multiple candidates | CALLS |
| Instance dispatch | `obj.method()` (no type) | Requires type inference | CALLS |
| External call | `requests.get()` | Not in repo | CALLS |
| Decorator-altered | `@decorator def f():` | Binding changed | CALLS |
| `*args`/`**kwargs` in def | `def f(*a, **k):` | Unbounded signature | CALLS |
| Positional-only/keyword-only | `def f(a, /, *, b):` | Complex binding | CALLS |
| Lambda | `lambda x: x` | Anonymous | CALLS |
| Comprehension | `[f(x) for x in xs]` | Implicit scope | CALLS |

---

## Edge Cases & Exclusions

| Case | Handling |
|------|----------|
| Deleted file | No nodes/edges — caught by manifest diff |
| Symlink escape | Rejected at capture (NFR-02) |
| Binary/oversized file | Excluded at capture (NFR-05 guards) |
| Parse failure | File skipped, diagnostic recorded, no partial graph |
| Encoding error | File skipped, diagnostic recorded |
| Circular import | Both IMPORTS edges RESOLVED; cycle detected at query time |

---

## Negative Fixtures (Must Produce UNRESOLVED)

Each fixture in `tests/fixtures/` has a corresponding `expected_graph.json` with exact expected nodes/edges.

Fixtures covering unresolved patterns:
- `shadowing_pkg/` — parameter shadows outer function
- `dynamic_pkg/` — `getattr`, `**kwargs`, variable calls
- `ambiguous_pkg/` — multiple same-name definitions
- `external_pkg/` — calls to `requests`, `numpy`, etc.
- `decorator_pkg/` — decorators altering binding
- `star_import_pkg/` — `from x import *`

---

## Versioning

This spec is versioned with `contracts.py`. Changes require:
1. Update this document
2. Update fixture expected graphs
3. Update ADR-001
4. Coordinated review by both owners
5. G0 re-verification