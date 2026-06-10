from __future__ import annotations


class PartialDiscoveryError(Exception):
    def __init__(self, message: str, items: list[str]) -> None:
        super().__init__(message)
        self.items = items
