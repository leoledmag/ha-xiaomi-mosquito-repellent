"""Config flow for the Xiaomi Mosquito Repellent."""

from __future__ import annotations

import base64
import logging
import re
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .auth import XiaomiAuth, XiaomiCredentials, mask
from .cloud import XiaomiCloud
from .const import (
    CLOUD_REGIONS,
    CONF_BEACONKEY,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_REGION,
    CONF_CLOUD_USERNAME,
    CONF_CREDENTIALS,
    CONF_DEVICES,
    CONF_IGNORED,
    CONF_MAC,
    CONF_NAME,
    CONF_TOKEN,
    CONTROL_AUTO,
    CONTROL_MODES,
    DEFAULT_BLE_STALE,
    DEFAULT_CLOUD_POLL,
    DEFAULT_TABLET_LOW,
    DOMAIN,
    OPT_AUTO_ADD,
    OPT_BLE_ENCRYPT,
    OPT_BLE_POWER_CHAR,
    OPT_BLE_POWER_OFF,
    OPT_BLE_POWER_ON,
    OPT_BLE_STALE,
    OPT_CLOUD_POLL,
    OPT_CONTROL_MODE,
    OPT_DST_ADJUST,
    OPT_TABLET_LOW,
    SERVICE_FE95,
)
from .devices import (
    MAC_RE,
    account_unique_id,
    async_account_devices,
    async_complete_keys,
    configured_macs,
    norm_hex,
    norm_mac,
)
from .exceptions import (
    XiaomiCaptchaRequired,
    XiaomiCloudAuthError,
    XiaomiCloudError,
    XiaomiConnectionError,
    XiaomiVerificationRequired,
)
from .mibeacon import is_wx08zm

_LOGGER = logging.getLogger(__name__)

# Xiaomi Cloud Camera (same author) stores the same session format.
CAMERA_DOMAIN = "xiaomi_cloud_camera"
CONF_REUSE_ENTRY = "entry_id"

HEX_RE = re.compile(r"^[0-9a-f]*$")
_norm_mac = norm_mac
_norm_hex = norm_hex


class WX08ZMConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 2

    def __init__(self) -> None:
        """Initialize."""
        self._discovered_mac: str | None = None
        self._session: aiohttp.ClientSession | None = None
        self._auth: XiaomiAuth | None = None
        self._cloud: XiaomiCloud | None = None
        self._username: str = ""
        self._region: str = "de"
        self._captcha_image: str = ""
        self._verify_method: str = ""
        self._verify_target: str = ""
        self._devices: dict[str, dict[str, Any]] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return WX08ZMOptionsFlow()

    # ------------------------------------------------------------ discovery
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a device found by Bluetooth (adapter or ESPHome proxy)."""
        data = discovery_info.service_data.get(SERVICE_FE95)
        if not data or not is_wx08zm(data):
            return self.async_abort(reason="not_supported")
        mac = discovery_info.address.upper()
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()
        if mac in configured_macs(self.hass):
            return self.async_abort(reason="already_configured")
        accounts = [
            entry
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entry.data.get(CONF_CREDENTIALS)
        ]
        if accounts:
            # a Xiaomi account is set up: it adds its own repellents by itself
            for entry in accounts:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_abort(reason="account_sync")
        self._discovered_mac = mac
        self.context["title_placeholders"] = {"name": f"WX08ZM {mac[-5:]}"}
        return await self.async_step_user()

    # ----------------------------------------------------------------- user
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose how to obtain the keys."""
        menu = ["cloud", "manual"]
        if self._session_sources():
            menu.insert(1, "reuse")
        return self.async_show_menu(step_id="user", menu_options=menu)

    def _session_sources(self) -> dict[str, ConfigEntry]:
        """Xiaomi Cloud Camera entries with a session that can be copied."""
        return {
            entry.entry_id: entry
            for entry in self.hass.config_entries.async_entries(CAMERA_DOMAIN)
            if isinstance(entry.data.get(CONF_CREDENTIALS), Mapping)
            and entry.data[CONF_CREDENTIALS].get("pass_token")
        }

    async def async_step_reuse(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Copy the session of the Xiaomi Cloud Camera integration (no password login)."""
        sources = self._session_sources()
        if not sources:
            return self.async_abort(reason="no_session")
        if user_input is None and len(sources) == 1:
            user_input = {CONF_REUSE_ENTRY: next(iter(sources))}
        if user_input is not None:
            entry = sources[user_input[CONF_REUSE_ENTRY]]
            creds = XiaomiCredentials.from_dict(dict(entry.data[CONF_CREDENTIALS]))
            self._username = entry.data.get("username", "")
            self._region = entry.data.get(CONF_CLOUD_REGION) or entry.data.get("region") or "de"
            if self._region not in CLOUD_REGIONS:
                self._region = "de"
            _LOGGER.debug("Reusing the Xiaomi session of %s", entry.title)
            return await self._logged_in(creds)
        return self.async_show_form(
            step_id="reuse",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_REUSE_ENTRY): vol.In(
                        {entry_id: entry.title for entry_id, entry in sources.items()}
                    )
                }
            ),
        )

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            # Own session without cookie jar: login cookies are handled by hand.
            self._session = async_create_clientsession(
                self.hass, cookie_jar=aiohttp.DummyCookieJar()
            )
        return self._session

    def _cloud_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_CLOUD_USERNAME, default=self._username): str,
                vol.Required(CONF_CLOUD_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_CLOUD_REGION, default=self._region): SelectSelector(
                    SelectSelectorConfig(
                        options=list(CLOUD_REGIONS),
                        translation_key="region",
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )

    async def _run(self, coro) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Run one login step: return the next flow step or the form errors."""
        try:
            creds: XiaomiCredentials = await coro
        except XiaomiCaptchaRequired as err:
            self._captcha_image = base64.b64encode(err.image).decode()
            return await self.async_step_captcha(), {}
        except XiaomiVerificationRequired as err:
            self._verify_method = err.method
            self._verify_target = err.target
            return await self.async_step_verify(), {}
        except XiaomiCloudAuthError:
            return None, {"base": "invalid_auth"}
        except XiaomiConnectionError:
            return None, {"base": "cannot_connect"}
        except XiaomiCloudError as err:
            _LOGGER.warning("Xiaomi login rejected: %s", err)
            return None, {"base": "login_failed"}
        return await self._logged_in(creds), {}

    async def _logged_in(self, creds: XiaomiCredentials) -> ConfigFlowResult:
        """Login finished: re-auth update or list the account's repellents."""
        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            old = entry.data.get(CONF_CREDENTIALS) or {}
            if old.get("user_id") and str(old["user_id"]) != creds.user_id:
                return self.async_abort(reason="wrong_account")
            return self.async_update_reload_and_abort(
                entry,
                data={
                    **entry.data,
                    CONF_CLOUD_USERNAME: self._username,
                    CONF_CREDENTIALS: creds.as_dict(),
                },
            )
        _LOGGER.debug("Xiaomi account logged in (userId=%s)", mask(creds.user_id))
        await self.async_set_unique_id(account_unique_id(creds.user_id, self._region))
        self._abort_if_unique_id_configured()
        self._cloud = XiaomiCloud(self._get_session(), creds, self._region)
        try:
            devices = await async_account_devices(self._cloud)
        except XiaomiCloudError as err:
            _LOGGER.warning("Could not list Xiaomi devices: %s", err)
            return self.async_abort(reason="cannot_connect")
        taken = configured_macs(self.hass)
        self._devices = {mac: dev for mac, dev in devices.items() if mac not in taken}
        if not self._devices:
            return self.async_abort(reason="no_devices")
        return await self.async_step_select()

    async def async_step_cloud(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Log in to the Xiaomi account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._username = user_input[CONF_CLOUD_USERNAME].strip()
            self._region = user_input[CONF_CLOUD_REGION]
            self._auth = XiaomiAuth(self._get_session())
            result, errors = await self._run(
                self._auth.login(self._username, user_input[CONF_CLOUD_PASSWORD])
            )
            if result is not None:
                return result
        return self.async_show_form(
            step_id="cloud", data_schema=self._cloud_schema(), errors=errors
        )

    async def async_step_captcha(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Xiaomi asks for a captcha."""
        errors: dict[str, str] = {}
        if user_input is not None and self._auth is not None:
            result, errors = await self._run(self._auth.submit_captcha(user_input["captcha"]))
            if result is not None:
                return result
        return self.async_show_form(
            step_id="captcha",
            data_schema=vol.Schema({vol.Required("captcha"): str}),
            errors=errors,
            description_placeholders={
                "captcha_img": f'<img src="data:image/jpeg;base64,{self._captcha_image}"/>'
            },
        )

    async def async_step_verify(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Two-step verification: Xiaomi sent a code by SMS or email."""
        errors: dict[str, str] = {}
        if user_input is not None and self._auth is not None:
            result, errors = await self._run(self._auth.submit_verification(user_input["code"]))
            if result is not None:
                return result
        return self.async_show_form(
            step_id="verify",
            data_schema=vol.Schema({vol.Required("code"): str}),
            errors=errors,
            description_placeholders={
                "method": self._verify_method,
                "target": self._verify_target,
            },
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The Xiaomi session expired and could not be renewed."""
        self._username = entry_data.get(CONF_CLOUD_USERNAME, "")
        self._region = entry_data.get(CONF_CLOUD_REGION, "de")
        if self._session_sources():
            return self.async_show_menu(step_id="reauth", menu_options=["reauth_confirm", "reuse"])
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._auth = XiaomiAuth(self._get_session())
            result, errors = await self._run(
                self._auth.login(self._username, user_input[CONF_CLOUD_PASSWORD])
            )
            if result is not None:
                return result
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CLOUD_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            errors=errors,
            description_placeholders={"username": self._username},
        )

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the repellents of the account (all of them by default)."""
        assert self._cloud is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = {mac: dict(self._devices[mac]) for mac in user_input[CONF_DEVICES]}
            if not chosen:
                errors["base"] = "no_device_selected"
            else:
                try:
                    await async_complete_keys(self._cloud, chosen)
                except XiaomiCloudError as err:
                    _LOGGER.warning("Could not get the beacon keys: %s", err)
                    return self.async_abort(reason="cannot_connect")
                return self.async_create_entry(
                    title=self._username or "Xiaomi",
                    data={
                        CONF_CLOUD_USERNAME: self._username,
                        CONF_CLOUD_REGION: self._region,
                        CONF_CREDENTIALS: self._cloud.credentials.as_dict(),
                        CONF_DEVICES: chosen,
                        CONF_IGNORED: sorted(set(self._devices) - set(chosen)),
                    },
                    options=_default_options(),
                )

        options = [
            SelectOptionDict(value=mac, label=f"{dev[CONF_NAME]} ({mac})")
            for mac, dev in self._devices.items()
        ]
        return self.async_show_form(
            step_id="select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICES, default=list(self._devices)): SelectSelector(
                        SelectSelectorConfig(
                            options=options, multiple=True, mode=SelectSelectorMode.LIST
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"count": str(len(self._devices))},
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Enter MAC, token and beacon key by hand (no cloud)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            mac = _norm_mac(user_input[CONF_MAC])
            token = _norm_hex(user_input.get(CONF_TOKEN))
            key = _norm_hex(user_input.get(CONF_BEACONKEY))
            if not MAC_RE.match(mac):
                errors[CONF_MAC] = "invalid_mac"
            elif token and (len(token) != 24 or not HEX_RE.match(token)):
                errors[CONF_TOKEN] = "invalid_token"
            elif key and (len(key) not in (24, 32) or not HEX_RE.match(key)):
                errors[CONF_BEACONKEY] = "invalid_beaconkey"
            else:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured()
                if mac in configured_macs(self.hass):
                    return self.async_abort(reason="already_configured")
                name = f"WX08ZM {mac[-5:]}"
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_DEVICES: {
                            mac: {CONF_NAME: name, CONF_TOKEN: token, CONF_BEACONKEY: key}
                        }
                    },
                    options=_default_options(),
                )

        default_mac = self._discovered_mac or ""
        if not default_mac:
            for info in async_discovered_service_info(self.hass, connectable=False):
                data = info.service_data.get(SERVICE_FE95)
                if data and is_wx08zm(data):
                    default_mac = info.address.upper()
                    break
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_MAC, default=default_mac): str,
                    vol.Optional(CONF_TOKEN, default=""): str,
                    vol.Optional(CONF_BEACONKEY, default=""): str,
                }
            ),
            errors=errors,
        )


def _default_options() -> dict[str, Any]:
    return {
        OPT_CONTROL_MODE: CONTROL_AUTO,
        OPT_CLOUD_POLL: DEFAULT_CLOUD_POLL,
        OPT_BLE_STALE: DEFAULT_BLE_STALE,
        OPT_TABLET_LOW: DEFAULT_TABLET_LOW,
        OPT_BLE_POWER_CHAR: "",
        OPT_BLE_POWER_ON: "",
        OPT_BLE_POWER_OFF: "",
        OPT_BLE_ENCRYPT: True,
        OPT_AUTO_ADD: True,
        OPT_DST_ADJUST: True,
    }


class WX08ZMOptionsFlow(OptionsFlow):
    """Options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            for key in (OPT_BLE_POWER_ON, OPT_BLE_POWER_OFF):
                user_input[key] = _norm_hex(user_input.get(key))
                if not HEX_RE.match(user_input[key]) or len(user_input[key]) % 2:
                    errors[key] = "invalid_hex"
            user_input[OPT_BLE_POWER_CHAR] = (
                (user_input.get(OPT_BLE_POWER_CHAR) or "").strip().lower()
            )
            if not errors:
                return self.async_create_entry(data=user_input)

        opts = {**_default_options(), **self.config_entry.options}
        if user_input:
            opts.update(user_input)
        schema = vol.Schema(
            {
                vol.Required(OPT_CONTROL_MODE, default=opts[OPT_CONTROL_MODE]): SelectSelector(
                    SelectSelectorConfig(
                        options=list(CONTROL_MODES),
                        translation_key="control_mode",
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(OPT_CLOUD_POLL, default=opts[OPT_CLOUD_POLL]): NumberSelector(
                    NumberSelectorConfig(min=0, max=120, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(OPT_BLE_STALE, default=opts[OPT_BLE_STALE]): NumberSelector(
                    NumberSelectorConfig(min=1, max=240, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(OPT_TABLET_LOW, default=opts[OPT_TABLET_LOW]): NumberSelector(
                    NumberSelectorConfig(min=0, max=100, step=1, mode=NumberSelectorMode.SLIDER)
                ),
                vol.Optional(OPT_BLE_POWER_CHAR, default=opts[OPT_BLE_POWER_CHAR]): str,
                vol.Optional(OPT_BLE_POWER_ON, default=opts[OPT_BLE_POWER_ON]): str,
                vol.Optional(OPT_BLE_POWER_OFF, default=opts[OPT_BLE_POWER_OFF]): str,
                vol.Required(OPT_BLE_ENCRYPT, default=opts[OPT_BLE_ENCRYPT]): BooleanSelector(),
                vol.Required(OPT_DST_ADJUST, default=opts[OPT_DST_ADJUST]): BooleanSelector(),
            }
        )
        if self.config_entry.data.get(CONF_CREDENTIALS):
            schema = schema.extend(
                {vol.Required(OPT_AUTO_ADD, default=opts[OPT_AUTO_ADD]): BooleanSelector()}
            )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
