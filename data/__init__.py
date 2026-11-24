"""Синтетический демо-мир сети ОПС для «Почта.ЭнергоПаспорт» (Трек 3)."""

from __future__ import annotations

from typing import Any

__all__ = [
    "generate_dataset",
    "build_tariffs_lookup",
    "group_equipment_by_office",
    "compute_annual_costs_by_office",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from . import generate_seed

        return getattr(generate_seed, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

