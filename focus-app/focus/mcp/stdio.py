"""One strict UTF-8 JSON-RPC object per input line. No startup banner."""

import secrets
import sys

from focus.codec import canonical_bytes, strict_loads
from focus.mcp.server import dispatch, rpc_error
from focus.web.envelope import ApiError


def run(services, persona=None) -> int:
    from flask import request

    from focus.web.app import create_app
    from focus.web.operations import REGISTRY
    from focus.web.security import RequestContext, demo_login, resolve_identity

    settings = services.settings
    app = create_app(services=services)
    with app.test_request_context("/mcp", method="POST"):
        try:
            if persona is not None:
                demo_login(persona, settings)
            identity = resolve_identity(request, settings)
        except ApiError:
            return 2
        stream = sys.stdin.buffer
        limit = settings.max_content_length
        while line := stream.readline(limit + 1):
            if len(line) > limit:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(limit + 1)
                response = rpc_error(-32600)
            else:
                try:
                    payload = strict_loads(line)
                except ValueError:
                    response = rpc_error(-32700)
                else:
                    ctx = RequestContext(identity, settings, services, secrets.token_hex(16))
                    response = dispatch(payload, ctx, REGISTRY)
            if response is not None:
                sys.stdout.buffer.write(canonical_bytes(response) + b"\n")
                sys.stdout.buffer.flush()
    return 0
