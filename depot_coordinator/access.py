"""Step 2.3's checks of the caller, given, with the scope a supervisor holds to decide and, for Module 7's
telematics server, the scope to read the fleet. A refusal is a Refused.

In these steps the server is called in memory, and the tests set the caller where the SDK's sign-in puts it. At a
customer the same tools sit behind step 2.2's sign-in.
"""

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

SCOPES = {
    "fleet:read": "see where your depot's lorries are and when they are expected",
    "dock:read": "see the bays and the bookings at a depot",
    "dock:propose": "suggest a change to a booking for a person to approve",
    "dock:approve": "approve or reject a change to a booking, as a supervisor",
    "dock:approve-regional": "decide a change that waited too long at its depot, as the regional transport manager",
}
ASK_IT = "Ask Acme Freight's IT team."
DEPOT_OF = {"MID": "DEP-MID", "NW": "DEP-NW"}


class Refused(ToolError):
    """The caller may not do this."""


class Caller(BaseModel):
    """Who is calling, from the access token. client_id names the program (the supervisors' screen is one program,
    acme-ops-screen, for every supervisor); subject names who signed in, from the "sub" claim: a person's employee id
    such as emp-2214, or the program's own id when a program signed in as itself."""

    client_id: str
    scopes: list[str]
    depot: str | None
    subject: str = ""
    name: str | None = None  # the person's name, from the token's "name" claim, when a person signed in


def current_caller() -> Caller:
    access = get_access_token()
    if access is None:
        raise Refused("Sign in first.")
    claims = access.claims or {}
    depot = claims.get("depot")
    name = claims.get("name")
    return Caller(
        client_id=access.client_id,
        scopes=list(access.scopes),
        depot=str(depot) if depot else None,
        subject=access.subject or str(claims.get("sub") or access.client_id),
        name=str(name) if name else None,
    )


def require_scope(caller: Caller, scope: str) -> None:
    if scope not in caller.scopes:
        raise Refused(f"This needs the scope {scope}, to {SCOPES[scope]}, and your sign-in does not have it. {ASK_IT}")


def require_depot(caller: Caller, depot: str) -> None:
    if caller.depot is None:
        raise Refused(f"Your sign-in is for no depot. {ASK_IT}")
    if caller.depot != depot:
        raise Refused(f"Your sign-in is for {caller.depot} only, not {depot}.")
