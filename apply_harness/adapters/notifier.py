from dataclasses import dataclass
from typing import Literal, Protocol

DeliveryStatus = Literal["delivered", "failed", "unknown"]


@dataclass(frozen=True)
class SafeEvent:
    kind: str

    def __post_init__(self):
        if self.kind not in {"confirmed", "handoff", "unconfirmed", "stalled", "storage", "prior"}:
            raise ValueError("invalid event")


class Notifier(Protocol):
    def emit(self, event: SafeEvent) -> DeliveryStatus: ...
