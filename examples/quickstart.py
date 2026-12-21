"""Mint a token, start a session, redirect to Connect, then read accounts.

Run: FINATIC_API_KEY=fntc_sandbox_... python examples/quickstart.py
"""

from __future__ import annotations

import asyncio
import os

from finatic_server_python import ApiError, FinaticServer, success_data


async def main() -> None:
    finatic = FinaticServer(os.environ["FINATIC_API_KEY"])
    try:
        # Browser Client SDK: 90-second token. Never send the API key to a device.
        one_time_token = await finatic.get_token()
        print("token for the browser:", one_time_token[:6], "...")

        # Redirect flow: start a session, then send the user to Connect.
        session = await finatic.start_session()
        if not session["success"]:
            raise RuntimeError(session["error"])
        print("redirect to:", await finatic.get_portal_url(mode="dark"))

        # After account.grant.created: start a session for that portal user, then read.
        portal_user_id = os.environ.get("FINATIC_PORTAL_USER_ID")
        if portal_user_id:
            authed = await finatic.start_session(user_id=portal_user_id)
            if not authed["authenticated"]:
                raise RuntimeError(authed["error"] or "session is not authenticated")
            for account in success_data(await finatic.accounts_api.list_accounts()) or []:
                print(account.account_id, account.broker_id)
                async for order in finatic.iterate_orders(account.account_id, limit=100):
                    print(" ", order.order_id)
    except ApiError as error:
        print(error.status, error.code, error.category, error.trace_id)
        raise
    finally:
        await finatic.close()


if __name__ == "__main__":
    asyncio.run(main())
