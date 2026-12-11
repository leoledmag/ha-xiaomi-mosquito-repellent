#!/usr/bin/env python3
"""Talk to the WX08ZM from a PC (bleak) using the integration's code.

    pip install bleak cryptography
    python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --token <24hex> --dump
    python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --token <24hex> \
        --write <char-uuid> <hex> [--encrypt]
    python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --beaconkey <24hex> --listen 60
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict

from _loader import load
from bleak import BleakClient, BleakScanner

wx = load()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mac")
    parser.add_argument("--token")
    parser.add_argument("--beaconkey")
    parser.add_argument("--dump", action="store_true")
    parser.add_argument("--write", nargs=2, metavar=("CHAR", "HEX"))
    parser.add_argument("--encrypt", action="store_true")
    parser.add_argument("--listen", type=int, default=0, help="seconds to decode advertisements")
    parser.add_argument(
        "--notify", type=int, default=5, help="seconds to print notifications after writing"
    )
    args = parser.parse_args()

    if args.listen:
        key = bytes.fromhex(args.beaconkey) if args.beaconkey else None

        def on_adv(device, adv):
            if device.address.upper() != args.mac.upper():
                return
            data = adv.service_data.get(wx.const.SERVICE_FE95)
            if not data:
                return
            try:
                b = wx.mibeacon.parse_mibeacon(data, device.address, key)
                print(
                    f"rssi={adv.rssi} power={b.power} tablet={b.tablet} battery={b.battery} raw={data.hex()}"
                )
            except wx.mibeacon.MiBeaconError as err:
                print("undecoded", data.hex(), err)

        async with BleakScanner(on_adv):
            await asyncio.sleep(args.listen)
        return

    async with BleakClient(args.mac, timeout=20) as client:
        session = None
        if args.token:
            session = await wx.ble.legacy_login(client, bytes.fromhex(args.token))
            print("login OK, firmware", session.firmware)
        if args.dump:
            gatt = await wx.ble.dump_gatt(client, session)
            print(json.dumps([asdict(s) for s in gatt], indent=2))
        if args.write:
            char, payload = args.write
            for svc in client.services:
                for ch in svc.characteristics:
                    if "notify" in ch.properties:
                        try:
                            await client.start_notify(
                                ch,
                                lambda s, d, u=ch.uuid: print(
                                    "notify",
                                    u,
                                    bytes(d).hex(),
                                    session.decrypt(bytes(d)).hex() if session else "",
                                ),
                            )
                        except Exception:  # noqa: BLE001
                            pass
            await wx.ble.write_payload(client, session, char, bytes.fromhex(payload), args.encrypt)
            print("written")
            await asyncio.sleep(args.notify)


if __name__ == "__main__":
    asyncio.run(main())
