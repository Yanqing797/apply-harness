from typing import Protocol, TypedDict


class Proposal(TypedDict):
    field: str
    source: str


class ModelRunner(Protocol):
    def propose(self, prefix: bytes, context: bytes) -> Proposal: ...
