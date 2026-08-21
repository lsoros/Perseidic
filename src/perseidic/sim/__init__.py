"""Sim backend protocol."""

from __future__ import annotations

from typing import Optional, Protocol

from perseidic.protocol import RawSimResult, SimAction


class SimBackend(Protocol):
    def reset(self, config: dict) -> RawSimResult: ...

    def step(self, action: SimAction) -> RawSimResult: ...

    def close(self) -> None: ...
