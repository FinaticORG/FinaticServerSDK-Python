"""Static consumer contract for typed descriptor responses (generated models)."""

from typing_extensions import assert_type

from finatic_server_python.FinaticServer import FinaticServer


async def consume_descriptors(client: FinaticServer) -> None:
    orders = await client.orders.list("account-1") or []
    leg = orders[0].legs[0] if orders and orders[0].legs else None
    if leg is not None and leg.instrument is not None:
        assert_type(leg.instrument.finatic_instrument_id, str)

    positions = await client.positions.list("account-1") or []
    if positions and positions[0].instrument is not None:
        assert_type(positions[0].instrument.finatic_instrument_id, str)
