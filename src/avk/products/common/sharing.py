"""Formulas written once and owned by each component that shares them."""

from collections.abc import Callable
from types import FunctionType

from avk.model.lang import Component


def shares[C: type[Component]](*components: type[Component]) -> Callable[[C], C]:
    """Class decorator: the component owns the formulas and bindings of `components`, as if
    they were written in it. Reports and extensions then name the product's own component,
    never the shared one. The component's own `@override` replaces a shared formula."""

    def share(cls: C) -> C:
        written = {k: v for k, v in vars(cls).items() if not k.startswith("_")}
        shared: dict[str, object] = {}
        required: list[str] = []
        for component in components:
            for base in reversed(component.__mro__):
                if base in cls.__mro__:
                    continue
                shared |= {k: v for k, v in vars(base).items() if not k.startswith("_")}
                required += shared.pop("REQUIRES", ())  # type: ignore[call-overload]
        for name in shared.keys() & written.keys():
            if isinstance(written[name], FunctionType):
                if not written[name].__dict__.pop("__override__", False):
                    raise TypeError(f"{cls.__name__}.{name} replaces a shared formula: @override")
        required += written.pop("REQUIRES", ())
        # Shared members come first, as an inherited component's would.
        for name in written:
            delattr(cls, name)
        columns = shared | written
        for name, value in columns.items():
            setattr(cls, name, value)
        ports = tuple(dict.fromkeys(p for p in required if p not in columns))
        if ports:
            setattr(cls, "REQUIRES", ports)  # noqa: B010
        return cls

    return share
