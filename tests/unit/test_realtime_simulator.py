"""The realtime client against the shared protocol simulator (a real WebSocket server).

Scenarios live in tests/conformance/realtime-sim.json and the simulator in tests/conformance/realtime_sim.py;
both are byte-identical copies from FinaticORG/.github `sdk-conformance/` (spec: realtime-protocol.md).
A failure here is a behaviour difference from the other SDKs' realtime clients: fix the client, never loosen
the scenario.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from finatic_server_python.helpers.errors import ApiError
from finatic_server_python.realtime import RealtimeClient, RealtimeTicket

DIR = Path(__file__).resolve().parent.parent / "conformance"
SCENARIOS = json.loads((DIR / "realtime-sim.json").read_text())["scenarios"]
WAIT = 8.0


@pytest.fixture(scope="module")
def sim_port():
    proc = subprocess.Popen(
        [sys.executable, str(DIR / "realtime_sim.py"), "--exit-on-stdin-close"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    port = json.loads(proc.stdout.readline())["port"]
    yield port
    assert proc.stdin is not None
    proc.stdin.close()
    proc.wait(timeout=10)


def _http(method: str, url: str) -> tuple[int, Any]:
    request = urllib.request.Request(
        url, method=method, data=b"" if method == "POST" else None
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


async def _until(predicate, what) -> None:
    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0.01)

    try:
        await asyncio.wait_for(poll(), WAIT)
    except asyncio.TimeoutError:
        raise AssertionError(f"timed out waiting for {what()}") from None


def _subsequence(wanted: list[str], seen: list[str]) -> bool:
    it = iter(seen)
    return all(item in it for item in wanted)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
async def test_scenario(scenario: dict[str, Any], sim_port: int) -> None:
    base = f"http://127.0.0.1:{sim_port}/scenarios/{scenario['id']}"
    loop = asyncio.get_running_loop()

    def report() -> dict[str, Any]:
        return _http("GET", f"{base}/report")[1]

    async def get_ticket() -> RealtimeTicket:
        status, body = await loop.run_in_executor(None, _http, "POST", f"{base}/ticket")
        if status != 200:
            raise ApiError(f"ticket request failed ({status})", status)
        return RealtimeTicket(body["ticket"], body["url"], body.get("expiresAt"))

    client = RealtimeClient(get_ticket)
    delivered: list[str] = []
    statuses: list[str] = []
    errors: list[Any] = []
    gaps: list[dict[str, Any]] = []
    subs: dict[str, Any] = {}
    client.on_status_change(lambda status, error=None: statuses.append(status))
    client.on_error(errors.append)
    client.on_resume_gap(gaps.append)

    def on_event(message: dict[str, Any]) -> None:
        delivered.append(f"{message['subscriptionId']}:{message['event']['eventId']}")

    for step in scenario["client"]["steps"]:
        ((kind, arg),) = ((k, v) for k, v in step.items())
        if kind == "subscribe":
            for _ in range(arg.get("count", 1)):
                sub = client.subscribe(
                    on_event, events=arg.get("events"), accounts=arg.get("accounts")
                )
                subs[sub.id] = sub
        elif kind == "unsubscribe":
            subs[arg].unsubscribe()
        elif kind == "sleep_ms":
            await asyncio.sleep(arg / 1000)
        elif kind == "await":
            ((what, value),) = arg.items()
            checks = {
                "status": lambda: client.status == value,
                "delivered": lambda: len(delivered) >= value,
                "gaps": lambda: len(gaps) >= value,
                "errors": lambda: len(errors) >= value,
                "sockets_opened": lambda: report()["sockets_opened"] >= value,
                "sim_done": lambda: report()["done"],
            }
            await _until(
                checks[what],
                lambda: f"{what}={value} (statuses {statuses}, delivered {len(delivered)}, report {report()})",
            )
        else:
            raise AssertionError(f"unknown client step {step}")

    await asyncio.sleep(0.05)
    sim = report()
    expect = scenario["expect"]
    try:
        assert sim["violations"] == []
        assert sim["done"], sim
        if "delivered" in expect:
            assert delivered == expect["delivered"]
        if "delivered_count" in expect:
            assert len(delivered) == expect["delivered_count"]
        if "delivered_last" in expect:
            assert (
                delivered[-len(expect["delivered_last"]) :] == expect["delivered_last"]
            )
        if "final_status" in expect:
            assert client.status == expect["final_status"]
        if "error" in expect:
            assert (
                client.error is not None
                and client.error.code == expect["error"]["code"]
            )
        if "errors" in expect:
            assert [
                {
                    k: v
                    for k, v in zip(
                        ("code", "subscriptionId"), (e.code, e.subscription_id)
                    )
                    if k in want
                }
                for e, want in zip(errors, expect["errors"])
            ] == expect["errors"]
            assert len(errors) == len(expect["errors"])
        if "gaps" in expect:
            assert gaps == expect["gaps"]
        if "statuses_in_order" in expect:
            assert _subsequence(expect["statuses_in_order"], statuses), statuses
        ceilings = expect.get("max_reconnect_delay_ms", [])
        for delay, ceiling in zip(sim["reconnect_delays_ms"], ceilings):
            assert ceiling is None or delay <= ceiling, sim["reconnect_delays_ms"]
        for key, value in expect.get("sim", {}).items():
            assert sim[key] == value, (key, sim)
    finally:
        await client.close()
