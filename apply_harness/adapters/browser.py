"""Filling does not include an action primitive."""
from dataclasses import dataclass
from typing import Protocol

from ..evidence import Observation
from ..intent import ActionResult, OneUseGrant, Snapshot


@dataclass(frozen=True)
class SafePatch:
    field: str
    value: str


class BrowserAdapter(Protocol):
    def observe(self) -> Snapshot: ...
    def fill(self, patch: SafePatch) -> Snapshot: ...
    def read_receipt(self) -> Observation: ...


class SubmitPort(Protocol):
    def submit_once(self, grant: OneUseGrant) -> ActionResult: ...
