"""Config flow for the Xiaomi Mosquito Repellent WX08ZM."""

from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .cloud import (
    XiaomiCloud,
    XiaomiCloudAuthError,
    XiaomiCloudError,
    XiaomiCloudVerificationRequired,
    random_device_id,
)
from .const import (
    CLOUD_REGIONS,
    CONF_BEACONKEY,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_REGION,
    CONF_CLOUD_SESSION,
    CONF_CLOUD_USERNAME,
    CONF_DEVICE_ID,
    CONF_DID,
    CONF_MAC,
    CONF_TOKEN,
    CONTROL_AUTO,
    CONTROL_MODES,
    DEFAULT_BLE_STALE,
    DEFAULT_CLOUD_POLL,
    DEFAULT_TABLET_LOW,
    DOMAIN,
    OPT_BLE_ENCRYPT,
    OPT_BLE_POWER_CHAR,
    OPT_BLE_POWER_OFF,
    OPT_BLE_POWER_ON,
    OPT_BLE_STALE,
    OPT_CLOUD_POLL,
    OPT_CONTROL_MODE,
    OPT_TABLET_LOW,
    SERVICE_FE95,
    SUPPORTED_MODELS,
)
from .mibeacon import is_wx08zm

_LOGGER = logging.getLogger(__name__)

MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")
HEX_RE = re.compile(r"^[0-9a-f]*$")


def _norm_mac(mac: str) -> str:
    mac = mac.strip().upper().replace("-", ":")
    if ":" not in mac and len(mac) == 12:
        mac = ":".join(mac[i : i + 2] for i in range(0, 12, 2))
    return mac


def _norm_hex(value: str | None) -> str:
    return (value or "").strip().lower().replace(" ", "").replace(":", "")


class WX08ZMConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize."""
        self._discovered_mac: str | None = None
        self._cloud: XiaomiCloud | None = None
        self._cloud_input: dict[str, Any] = {}
        self._devices: dict[str, dict[str, Any]] = {}
        self._verify_url: str | None = None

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
        self._discovered_mac = mac
        self.context["title_placeholders"] = {"name": f"WX08ZM {mac[-5:]}"}
        return await self.async_step_user()

    # ----------------------------------------------------------------- user
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose how to obtain the keys."""
        return self.async_show_menu(step_id="user", menu_options=["cloud", "manual"])

    async def async_step_cloud(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Log in to the Xiaomi account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._cloud_input = user_input
            return await self._async_cloud_login()

        schema = vol.Schema(
            {
                vol.Required(CONF_CLOUD_USERNAME, default=self._cloud_input.get(CONF_CLOUD_USERNAME, "")): str,
                vol.Required(CONF_CLOUD_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_CLOUD_REGION, default=self._cloud_input.get(CONF_CLOUD_REGION, "de")): SelectSelector(
                    SelectSelectorConfig(
                        options=list(CLOUD_REGIONS),
                        translation_key="region",
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="cloud", data_schema=schema, errors=errors)

    async def _async_cloud_login(self) -> ConfigFlowResult:
        data = self._cloud_input
        if self._cloud is None:
            self._cloud = XiaomiCloud(
                async_get_clientsession(self.hass),
                data[CONF_CLOUD_USERNAME],
                data[CONF_CLOUD_PASSWORD],
                data[CONF_CLOUD_REGION],
                device_id=random_device_id(),
            )
        else:
            self._cloud.username = data[CONF_CLOUD_USERNAME]
            self._cloud._password = data[CONF_CLOUD_PASSWORD]  # noqa: SLF001
            self._cloud.region = data[CONF_CLOUD_REGION]
        errors: dict[str, str] = {}
        try:
            await self._cloud.login()
            devices = await self._cloud.get_devices()
        except XiaomiCloudVerificationRequired as err:
            self._verify_url = err.url
            return await self.async_step_verify()
        except XiaomiCloudAuthError:
            errors["base"] = "invalid_auth"
        except XiaomiCloudError as err:
            _LOGGER.warning("Xiaomi cloud error: %s", err)
            errors["base"] = "cannot_connect"
        else:
            self._devices = {
                str(dev["did"]): dev
                for dev in devices
                if dev.get("model") in SUPPORTED_MODELS
            }
            if not self._devices:
                return self.async_abort(reason="no_devices")
            return await self.async_step_select()
        return self.async_show_form(
            step_id="cloud",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CLOUD_USERNAME, default=data[CONF_CLOUD_USERNAME]): str,
                    vol.Required(CONF_CLOUD_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Required(CONF_CLOUD_REGION, default=data[CONF_CLOUD_REGION]): SelectSelector(
                        SelectSelectorConfig(
                            options=list(CLOUD_REGIONS),
                            translation_key="region",
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_verify(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask the user to complete Xiaomi's verification in a browser, then retry."""
        if user_input is not None:
            return await self._async_cloud_login()
        return self.async_show_form(
            step_id="verify",
            data_schema=vol.Schema({}),
            description_placeholders={"url": self._verify_url or ""},
        )

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the device."""
        assert self._cloud is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            dev = self._devices[user_input[CONF_DID]]
            mac = _norm_mac(dev.get("mac") or "")
            if not MAC_RE.match(mac):
                return self.async_abort(reason="invalid_mac")
            await self.async_set_unique_id(mac)
            self._abort_if_unique_id_configured()
            beaconkey = None
            try:
                beaconkey = await self._cloud.get_beaconkey(str(dev["did"]))
            except XiaomiCloudError as err:
                _LOGGER.warning("Could not get the beacon key: %s", err)
            return self.async_create_entry(
                title=dev.get("name") or f"WX08ZM {mac[-5:]}",
                data={
                    CONF_MAC: mac,
                    CONF_DID: str(dev["did"]),
                    CONF_TOKEN: _norm_hex(dev.get("token")),
                    CONF_BEACONKEY: _norm_hex(beaconkey),
                    CONF_CLOUD_USERNAME: self._cloud_input[CONF_CLOUD_USERNAME],
                    CONF_CLOUD_PASSWORD: self._cloud_input[CONF_CLOUD_PASSWORD],
                    CONF_CLOUD_REGION: self._cloud_input[CONF_CLOUD_REGION],
                    CONF_DEVICE_ID: self._cloud.device_id,
                    CONF_CLOUD_SESSION: self._cloud.auth_data,
                },
                options=_default_options(),
            )

        options = {
            did: f"{dev.get('name', did)} ({_norm_mac(dev.get('mac') or '?')})"
            for did, dev in self._devices.items()
        }
        default = next(iter(options))
        if self._discovered_mac:
            for did, dev in self._devices.items():
                if _norm_mac(dev.get("mac") or "") == self._discovered_mac:
                    default = did
        return self.async_show_form(
            step_id="select",
            data_schema=vol.Schema({vol.Required(CONF_DID, default=default): vol.In(options)}),
            errors=errors,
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
                return self.async_create_entry(
                    title=f"WX08ZM {mac[-5:]}",
                    data={CONF_MAC: mac, CONF_TOKEN: token, CONF_BEACONKEY: key},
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
            user_input[OPT_BLE_POWER_CHAR] = (user_input.get(OPT_BLE_POWER_CHAR) or "").strip().lower()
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
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
