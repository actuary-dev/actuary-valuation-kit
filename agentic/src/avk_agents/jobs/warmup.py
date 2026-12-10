"""Warm kernels and the business-hours rule for cold compiles (plan section 6.1, G-10).

Valuation and Sensitivities runs of one product use the product's full valuation kernel; its
identity is listed without compiling by `avk.api.compile([code], listing=True)`. An identity is
warm when this workspace has seen it in a completed run (`warm-kernels.json`, written by the
worker from each run record) or when the engine's kernel cache holds its generated module
(`<AVK_CACHE_DIR>/kernels/<code>-<identity16>/`, the layout documented in
`src/avk/model/cache.py`). StressCapital, IFRS 17 and TechnicalProvisions use other kernel
identities that `compile` does not warm; this server does not materialise those run types.

A cold UNIT_LINKED kernel costs minutes (plan section 2.4), so during business hours
(`Settings.business_hours`, Monday to Friday) a job that would compile one is refused unless
the role allows it (`RoleLimits.allow_cold_compile`). `warm_products` compiles the valuation
kernels under the engine lock, for a worker to run at start outside business hours.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from avk.api import compile as compile_kernels

from avk_agents.config import Settings
from avk_agents.jobs.lock import engine_lock

WARM_FILE = "warm-kernels.json"
_WRITE = threading.Lock()


@lru_cache(maxsize=64)
def valuation_identity(product: str) -> str | None:
    """The product's valuation kernel identity, listed (emitted and hashed, not compiled)."""
    infos = compile_kernels([product], listing=True)
    return infos[0].identity if infos else None


def cache_root(settings: Settings) -> Path | None:
    if settings.kernel_cache is not None:
        return settings.kernel_cache
    configured = os.environ.get("AVK_CACHE_DIR")
    return Path(configured) if configured else None


def _record(settings: Settings) -> dict[str, dict[str, str]]:
    path = settings.home / WARM_FILE
    if not path.is_file():
        return {}
    data: dict[str, dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def is_warm(settings: Settings, product: str, identity: str) -> bool:
    if identity in _record(settings):
        return True
    root = cache_root(settings)
    return root is not None and (root / "kernels" / f"{product}-{identity[:16]}").is_dir()


def record_warm(settings: Settings, kernel_identities: dict[str, str]) -> None:
    """Remember identities a completed run on this machine has built or loaded."""
    with _WRITE:
        data = _record(settings)
        now = datetime.now(UTC).isoformat()
        for product, identity in kernel_identities.items():
            data.setdefault(identity, {"product": product, "seen_at": now})
        path = settings.home / WARM_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(pending, path)


def cold_products(settings: Settings, products: Iterable[str]) -> list[str]:
    """Products whose valuation kernel would be compiled cold."""
    cold = []
    for product in sorted(set(products)):
        identity = valuation_identity(product)
        if identity is None or not is_warm(settings, product, identity):
            cold.append(product)
    return cold


def in_business_hours(settings: Settings, now: datetime | None = None) -> bool:
    local = now or datetime.now().astimezone()
    start, end = settings.business_hours
    return local.weekday() < 5 and start <= local.hour < end


def refusal(
    settings: Settings,
    products: Iterable[str],
    *,
    allow_cold_compile: bool,
    now: datetime | None = None,
) -> str | None:
    """The G-10 refusal for these products now, or None."""
    cold = cold_products(settings, products)
    if not cold or allow_cold_compile or not in_business_hours(settings, now):
        return None
    start, end = settings.business_hours
    return (
        f"G-10: the kernel for {', '.join(cold)} is not warm, and cold compiles do not start "
        f"between {start:02d}:00 and {end:02d}:00 on working days"
    )


def warm_products(settings: Settings, products: Iterable[str]) -> dict[str, str]:
    """Compile (or load) each product's valuation kernel under the engine lock."""
    identities = {}
    with engine_lock(settings.engine_lock):
        for info in compile_kernels(sorted(set(products))):
            if info.identity is not None:
                identities[info.code] = info.identity
    record_warm(settings, identities)
    return identities
