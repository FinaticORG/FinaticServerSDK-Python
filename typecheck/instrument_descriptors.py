"""Static consumer contract for typed descriptor responses (generated models)."""

from typing_extensions import assert_type

from finatic_server_python.FinaticServer import FinaticServer
from finatic_server_python.helpers.envelope import success_data


async def consume_descriptors(client: FinaticServer) -> None:
    orders = success_data(await client.accounts_api.list_orders("account-1")) or []
    leg = orders[0].legs[0] if orders and orders[0].legs else None
    if leg is not None and leg.instrument is not None:
        assert_type(leg.instrument.finatic_instrument_id, str)

    positions = success_data(await client.accounts_api.list_positions("account-1")) or []
    if positions and positions[0].instrument is not None:
        assert_type(positions[0].instrument.finatic_instrument_id, str)
