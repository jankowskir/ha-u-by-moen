"""Button platform for U by Moen."""
import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from homeassistant.exceptions import HomeAssistantError
from .api import MoenApiError
from .const import DOMAIN, ATTR_PRESETS
from .coordinator import MoenDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Moen button entities."""
    coordinator: MoenDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]
    api = hass.data[DOMAIN][entry.entry_id]["api"]

    entities = []
    for serial_number, device_data in coordinator.data.items():
        # Add preset buttons
        presets = device_data.get(ATTR_PRESETS, [])
        for preset in presets:
            position = preset.get("position")
            if position:
                entities.append(
                    MoenPresetButton(coordinator, api, serial_number, position)
                )

    entities.append(MoenRecoveryTestButton(api, coordinator, entry.entry_id))
    async_add_entities(entities)


class MoenPresetButton(CoordinatorEntity, ButtonEntity):
    """Representation of a Moen shower preset button."""

    _attr_icon = "mdi:playlist-star"

    def __init__(
        self,
        coordinator: MoenDataUpdateCoordinator,
        api,
        serial_number: str,
        preset_position: int,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._api = api
        self._serial_number = serial_number
        self._preset_position = preset_position
        self._attr_unique_id = f"{serial_number}_preset_{preset_position}"

    @property
    def device_info(self):
        """Return device information."""
        device_data = self.coordinator.data[self._serial_number]
        return {
            "identifiers": {(DOMAIN, self._serial_number)},
            "name": device_data.get("name", f"Moen Shower {self._serial_number}"),
            "manufacturer": "Moen",
            "model": "U by Moen Shower",
            "sw_version": device_data.get("current_firmware_version"),
        }

    @property
    def name(self) -> str:
        """Return the name of the preset button."""
        device_data = self.coordinator.data[self._serial_number]
        device_name = device_data.get("name", f"Shower {self._serial_number}")

        preset = self._get_preset_data()
        if preset:
            preset_title = preset.get("title", f"Preset {self._preset_position}")
            return f"{device_name} {preset_title}"

        return f"{device_name} Preset {self._preset_position}"

    async def async_press(self) -> None:
        """Handle the button press."""
        _LOGGER.debug(
            "Activating preset %d on device %s",
            self._preset_position,
            self._serial_number,
        )
        try:
            await self._api.activate_preset(self._serial_number, self._preset_position)
        except MoenApiError as err:
            raise HomeAssistantError(str(err)) from err
        # State will update via Pusher client-state-reported event

    def _get_preset_data(self) -> dict:
        """Get the preset data for this position."""
        device_data = self.coordinator.data[self._serial_number]
        presets = device_data.get(ATTR_PRESETS, [])
        for preset in presets:
            if preset.get("position") == self._preset_position:
                return preset
        return {}

    @property
    def extra_state_attributes(self):
        """Return additional state attributes."""
        preset = self._get_preset_data()
        if not preset:
            return {}

        return {
            "target_temperature": preset.get("target_temperature"),
            "greeting": preset.get("greeting"),
            "timer_enabled": preset.get("timer_enabled"),
            "timer_length": preset.get("timer_length"),
            "ready_sounds_alert": preset.get("ready_sounds_alert"),
            "ready_pushes_notification": preset.get("ready_pushes_notification"),
        }


class MoenRecoveryTestButton(ButtonEntity):
    """Diagnostic test of the live control connection."""

    _attr_name = "Moen Test Connection Recovery"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:connection"

    def __init__(self, api, coordinator, entry_id):
        self._api = api
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry_id}_recovery_test"
        self._result = {}

    @property
    def extra_state_attributes(self):
        return self._result

    async def async_press(self):
        await self._coordinator.async_request_refresh()
        devices = self._coordinator.data
        if not devices or not self._coordinator.last_update_success:
            raise HomeAssistantError("Cannot verify shower state")
        # The existing power entities use the device mode field.
        if any(str(device.get("mode", "")).lower() != "off"
               for device in devices.values()):
            raise HomeAssistantError("Both showers must be off before testing")
        try:
            elapsed = await self._api.test_connection_recovery()
            self._result = {"result": "passed", "recovery_seconds": elapsed}
        except MoenApiError as err:
            self._result = {"result": "failed", "reason": str(err)}
            raise HomeAssistantError(str(err)) from err
        finally:
            self.async_write_ha_state()
