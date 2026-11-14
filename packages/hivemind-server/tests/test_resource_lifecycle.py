"""Regression coverage for resources that must stay bounded in the long-running server."""

import asyncio
import sqlite3
import threading

import httpx
import pytest

from conftest import Lifespan
from hivemind_server import app as appmod
from hivemind_server.config import Config
from hivemind_server.db import Database


async def _initialize(client, project, token):
    return await client.post(
        f"/p/{project.name}/mcp",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "lifecycle-test", "version": "1"}}})


def test_mcp_session_timeout_defaults_validates_and_reaches_manager(projects_dir, monkeypatch):
    cfg = Config()
    assert cfg.mcp_session_idle_timeout == 1800

    monkeypatch.setenv("HIVEMIND_MCP_SESSION_IDLE_TIMEOUT", "42.5")
    cfg = Config()
    app = appmod.build_app(cfg)
    assert app.state.mcp_session_manager.session_idle_timeout == 42.5

    monkeypatch.setenv("HIVEMIND_MCP_SESSION_IDLE_TIMEOUT", "0")
    with pytest.raises(ValueError, match="positive"):
        Config()


@pytest.mark.anyio
async def test_abandoned_mcp_session_is_reaped(env):
    application, project, token = env
    manager = application.state.mcp_session_manager
    manager.session_idle_timeout = 0.2
    transport = httpx.ASGITransport(app=application)

    async with Lifespan(application), httpx.AsyncClient(
            transport=transport, base_url="http://t", timeout=5) as client:
        response = await _initialize(client, project, token)
        assert response.status_code == 200
        assert len(manager._server_instances) == 1
        await asyncio.sleep(0.4)
        assert not manager._server_instances


def test_dead_worker_connections_are_closed_before_reuse(tmp_path):
    db = Database(tmp_path / "connections.db")
    worker_connections = []
    barrier = threading.Barrier(13)

    def open_connection():
        worker_connections.append(db.conn())
        barrier.wait()
        barrier.wait()

    workers = [threading.Thread(target=open_connection) for _ in range(12)]
    for worker in workers:
        worker.start()
    barrier.wait()  # every worker owns a live connection; none may be reaped yet
    assert len(db._connections) == 13  # main schema connection + twelve workers
    barrier.wait()
    for worker in workers:
        worker.join()

    assert db.close_stale_connections() == len(worker_connections)
    assert len(db._connections) == 1
    for connection in worker_connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
