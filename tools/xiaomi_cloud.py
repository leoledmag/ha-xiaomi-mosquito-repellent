#!/usr/bin/env python3
"""Xiaomi cloud helper for the WX08ZM.

* lists your zimi.mosq.* devices with MAC, did, BLE token and beacon key
  (what the integration's manual mode needs)
* --plugin downloads the official Mi Home plugin of zimi.mosq.v1 and scans it
  for the Bluetooth power command (see analyze_plugin.py)
* --get / --set read or write the MIoT power property through the cloud/hub

Usage:
    pip install aiohttp cryptography
    python3 tools/xiaomi_cloud.py --region de --plugin
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import zipfile
from pathlib import Path

import aiohttp
from _loader import load

wx = load()
cloud_mod = wx.cloud
auth_mod = wx.auth
exc = wx.exceptions


async def interactive_login(session: aiohttp.ClientSession, user: str, password: str):
    """Log in handling captcha and two-step verification on the terminal."""
    auth = auth_mod.XiaomiAuth(session)
    step = auth.login(user, password)
    while True:
        try:
            return await step
        except exc.XiaomiCaptchaRequired as err:
            path = Path("xiaomi_captcha.jpg")
            path.write_bytes(err.image)
            step = auth.submit_captcha(input(f"Captcha saved to {path.resolve()}. Text: "))
        except exc.XiaomiVerificationRequired as err:
            step = auth.submit_verification(
                input(f"Xiaomi sent a code by {err.method} to {err.target}. Code: ")
            )


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--user", help="Xiaomi account (email/phone/id)")
    parser.add_argument("--region", default="de", choices=["cn", "de", "us", "ru", "sg", "i2"])
    parser.add_argument(
        "--plugin", action="store_true", help="download and analyze the Mi Home plugin"
    )
    parser.add_argument("--out", default="wx08zm_plugin", help="output folder for --plugin")
    parser.add_argument(
        "--get", action="store_true", help="read power/tablet/battery from the cloud"
    )
    parser.add_argument("--set", choices=["on", "off"], help="write power through the cloud/hub")
    args = parser.parse_args()

    user = args.user or input("Xiaomi account: ")
    password = getpass.getpass("Password: ")
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        creds = await interactive_login(session, user, password)
        cloud = cloud_mod.XiaomiCloud(session, creds, args.region)
        devices = [
            d for d in await cloud.get_devices() if str(d.get("model", "")).startswith("zimi.mosq")
        ]
        if not devices:
            print("No zimi.mosq.* device in this account/region")
        for dev in devices:
            did = str(dev["did"])
            try:
                key = await cloud.get_beaconkey(did)
            except exc.XiaomiCloudError as err:
                key = f"<error {err}>"
            print(
                json.dumps(
                    {
                        "name": dev.get("name"),
                        "model": dev.get("model"),
                        "did": did,
                        "mac": dev.get("mac"),
                        "token": dev.get("token"),
                        "beaconkey": key,
                        "online": dev.get("isOnline"),
                        "parent_id": dev.get("parent_id"),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            if args.get:
                print(await cloud.get_props(did, [(4, 1), (2, 1), (3, 1)]))
            if args.set:
                try:
                    print(await cloud.set_prop(did, 4, 1, args.set == "on"))
                except exc.XiaomiCloudError as err:
                    print(f"cloud set failed: {err}")

        if args.plugin:
            info = await cloud.fetch_plugin("zimi.mosq.v1")
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "fetch_plugin.json").write_text(json.dumps(info, indent=2, ensure_ascii=False))
            urls = []

            def walk(obj):
                if isinstance(obj, dict):
                    for v in obj.values():
                        walk(v)
                elif isinstance(obj, list):
                    for v in obj:
                        walk(v)
                elif isinstance(obj, str) and obj.startswith("http"):
                    urls.append(obj)

            walk(info)
            print(f"plugin answer saved to {out / 'fetch_plugin.json'}; urls: {urls}")
            for idx, url in enumerate(urls):
                async with session.get(url) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.read()
                path = out / f"plugin_{idx}.bin"
                path.write_bytes(data)
                if zipfile.is_zipfile(path):
                    with zipfile.ZipFile(path) as zf:
                        zf.extractall(out / f"plugin_{idx}")
                    print(f"extracted {path}")
            print("Now run: python3 tools/analyze_plugin.py", out)


if __name__ == "__main__":
    asyncio.run(main())
