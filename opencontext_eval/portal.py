"""The City's open data, asked directly: what a copy of OpenContext should have said.

Give it a recorder's ``answer`` and it sees exactly the data the copies see. On its own
it asks data.boston.gov.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from opencontext_eval.recorder import PortalOutage, PortalReply, ask_city

__all__ = ["Portal", "PortalRefused"]


class PortalRefused(Exception):
    """The City's site said no, or couldn't give the whole answer. Ours to fix, not a copy's."""


class Portal:
    def __init__(self, ask: Callable[[str, bytes], PortalReply] = ask_city) -> None:
        self._ask_city = ask

    def ask(self, action: str, **request: Any) -> dict[str, Any]:
        reply = self._ask_city(action, json.dumps(request).encode())
        if reply.status == 429 or reply.status >= 500:  # how a recorder reports an outage
            raise PortalOutage(f"{action}: HTTP {reply.status}")
        try:
            answer = json.loads(reply.body)
        except ValueError:
            answer = {}
        if reply.status != 200 or not answer.get("success"):
            raise PortalRefused(f"{action}: HTTP {reply.status}: {json.dumps(answer.get('error') or reply.body[:200].decode(errors='replace'))}")
        return answer["result"]

    def sql(self, query: str) -> list[dict[str, Any]]:
        """Every row. A result the City cut short is refused: it is not a fact."""
        result = self.ask("datastore_search_sql", sql=query)
        if result.get("records_truncated"):
            raise PortalRefused(f"the City cut this off at its limit of 32,000 rows: {query}")
        return result["records"]

    def table(self, resource_id: str, **request: Any) -> dict[str, Any]:
        """Rows of one table, with its columns (``fields``) and how many rows match (``total``)."""
        return self.ask("datastore_search", resource_id=resource_id, **request)

    def dataset(self, name: str) -> dict[str, Any]:
        return self.ask("package_show", id=name)
