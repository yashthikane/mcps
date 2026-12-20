# mcp_instance.py — Shared FastMCP server instance
# All tool modules import `mcp` from here to register their tools.

from fastmcp import FastMCP
from fastmcp.server.middleware import Middleware

mcp = FastMCP("Donna")


class Scope(Middleware):
    """Whose account a tool call runs as. A signed-in teammate's web chat sends their account id as request metadata
    (hub.SCOPE_META); for that one call the vault then reads THEIR Google and Notion secrets, never the owner's.
    A tool runs in this server's own task, so the caller's context variables don't reach it by themselves."""

    async def on_call_tool(self, context, call_next):
        from donna import vault
        scope = ""
        try:
            meta = context.fastmcp_context.request_context.meta
            scope = str((getattr(meta, "model_extra", None) or {}).get("donna_scope") or "")
        except Exception:  # noqa: BLE001 - no request metadata: the owner
            scope = ""
        with vault.scoped(scope):
            return await call_next(context)


mcp.add_middleware(Scope())
