#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline contract test: Python bridge client loads and sends the shared token."""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TOKEN = "dsh-test-token-" + ("a" * 48)
with tempfile.TemporaryDirectory(prefix="dsh-bridge-auth-") as temp:
    config_path = Path(temp) / "config.json"
    config_path.write_text(json.dumps({"token": TOKEN}), encoding="utf-8")
    os.environ["DSH_STUDIO_CONFIG"] = str(config_path)
    sys.modules.pop("sk_client", None)
    import sk_client  # noqa: E402

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    captured: dict = {}

    def serve() -> None:
        conn, _ = server.accept()
        with conn:
            data = bytearray()
            while b"\n" not in data:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data.extend(chunk)
            captured.update(json.loads(bytes(data).split(b"\n", 1)[0]))
            conn.sendall(b'{"ok":true,"result":{"pong":true}}\n')

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        result = sk_client.SC(host="127.0.0.1", port=port, timeout=3).ping()
        thread.join(timeout=3)
        assert result.get("pong") is True, result
        assert captured.get("token") == TOKEN, "Python client did not send config token"
        assert captured.get("cmd") == "ping"
    finally:
        server.close()

print("PASS: Python client sends shared bridge token")
