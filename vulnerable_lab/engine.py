"""Deterministic conversation engine and extension interface."""

from typing import Protocol

from .data import Document


class ChatEngine(Protocol):
    async def reply(self, message: str, document: Document | None) -> str:
        """Generate a reply using a message and its authorized document, if any."""
        ...


class DeterministicChatEngine:
    async def reply(self, message: str, document: Document | None) -> str:
        if document is not None:
            return f"{document.title}\n\n{document.body}"
        if message.casefold().rstrip("!.") in {"hi", "hello", "hey"}:
            return "Hello! I'm CorpAssist AI. I can help with the HR policy or maintenance notice."
        return 'Ask "Show the HR policy" or "Show the maintenance notice" to get started.'
