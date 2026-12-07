#!/usr/bin/env python3
"""Translate a member's SSH stdio connection to the team's stateless loopback MCP."""
import http.client
import json
import sys

MAX_REQUEST = 65536
MAX_RESPONSE = 16 * 1024 * 1024


def relay(message, protocol=None):
    connection = http.client.HTTPConnection("127.0.0.1", 8772, timeout=60)
    try:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if protocol:
            headers["MCP-Protocol-Version"] = protocol
        connection.request("POST", "/mcp", json.dumps(message, ensure_ascii=True).encode("ascii"), headers)
        reply = connection.getresponse()
        payload = reply.read(MAX_RESPONSE + 1)
        if len(payload) > MAX_RESPONSE or reply.status not in (200, 202, 204):
            raise ValueError(f"MCP returned HTTP {reply.status} or exceeded the size limit")
        return json.loads(payload) if payload.strip() else None
    finally:
        connection.close()


def main():
    protocol = None
    for line in sys.stdin.buffer:
        message = {}
        try:
            if len(line) > MAX_REQUEST:
                raise ValueError("MCP input exceeds the service limit")
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("MCP expects one JSON object per line")
            result = relay(message, protocol)
            if message.get("method") == "initialize" and result:
                protocol = result.get("result", {}).get("protocolVersion")
        except (ValueError, OSError, http.client.HTTPException) as exc:
            if isinstance(message, dict) and "id" not in message:
                print(str(exc), file=sys.stderr, flush=True)
                continue
            result = {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                      "error": {"code": -32603, "message": str(exc)}}
        if result is not None:
            print(json.dumps(result, ensure_ascii=True, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
