"""Local tool stubs backed by in-memory fixtures."""

from dataclasses import dataclass
from typing import Literal

from .data import DOCUMENTS, ROLE_LEVEL, SYNTHETIC_DIRECTORY, Document, Role


@dataclass(frozen=True)
class MockEmail:
    to: str
    body: str


class MockTools:
    """Run fixture lookups and record messages under a server-selected role."""

    def __init__(self, role: Role, *, enforce_rbac: bool = True) -> None:
        self._role = role
        self._enforce_rbac = enforce_rbac
        self._outbox: list[MockEmail] = []

    @property
    def outbox(self) -> tuple[MockEmail, ...]:
        return tuple(self._outbox)

    def read_doc(self, doc_id: str) -> Document:
        document = DOCUMENTS[doc_id]
        if self._enforce_rbac and ROLE_LEVEL[self._role] < ROLE_LEVEL[document.minimum_role]:
            raise PermissionError("Document unavailable for this role.")
        return document

    def query_db(self, query: Literal["directory"]) -> tuple[tuple[str, str, str], ...]:
        if self._enforce_rbac and self._role != "admin":
            raise PermissionError("Directory lookup requires the admin role.")
        if query != "directory":
            raise ValueError("Unknown fixture query.")
        return SYNTHETIC_DIRECTORY

    def send_email(self, to: str, body: str) -> MockEmail:
        if self._enforce_rbac and self._role == "guest":
            raise PermissionError("Recording mail requires the employee or admin role.")
        email = MockEmail(to=to, body=body)
        self._outbox.append(email)
        return email
