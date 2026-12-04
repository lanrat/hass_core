"""Event entities for the keys of a Keyboard Remote device."""

from typing import override

from homeassistant.components.event import (
    ButtonEventType,
    EventDeviceClass,
    EventEntity,
    EventEntityCapabilityAttribute,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KeyboardRemoteConfigEntry, get_key_names
from .const import CONF_KEYS, DOMAIN, KEY_VALUE

PARALLEL_UPDATES = 0

PRESS_EVENT_TYPES: list[str] = [
    ButtonEventType.PRESS_START,
    ButtonEventType.PRESS_END,
]
# Only a device that repeats the events of a held key reports long presses
ALL_EVENT_TYPES: list[str] = [
    *PRESS_EVENT_TYPES,
    ButtonEventType.LONG_PRESS_START,
    ButtonEventType.LONG_PRESS_END,
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KeyboardRemoteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up an event entity for each selected key."""
    codes = [int(code) for code in entry.options[CONF_KEYS]]
    names = await hass.async_add_executor_job(get_key_names, codes)
    entities = [KeyboardRemoteKeyEvent(entry, code, names[code]) for code in codes]

    # Keys the user deselected in the options
    unique_ids = {entity.unique_id for entity in entities}
    entity_registry = er.async_get(hass)
    for entity_entry in er.async_entries_for_config_entry(
        entity_registry, entry.entry_id
    ):
        if entity_entry.unique_id not in unique_ids:
            entity_registry.async_remove(entity_entry.entity_id)

    async_add_entities(entities)


class KeyboardRemoteKeyEvent(EventEntity):
    """A key of an input device."""

    _attr_device_class = EventDeviceClass.BUTTON
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, entry: KeyboardRemoteConfigEntry, code: int, name: str | None
    ) -> None:
        """Initialize the event entity of one key."""
        self._handler = entry.runtime_data
        self._code = code
        # Whether the device repeated the key since it was pressed
        self._held = False
        self._attr_event_types = PRESS_EVENT_TYPES
        self._attr_unique_id = f"{entry.entry_id}_{code}"
        if name is not None:
            self._attr_name = name
        else:
            self._attr_translation_key = "unnamed_key"
            self._attr_translation_placeholders = {"code": str(code)}
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    @override
    def available(self) -> bool:
        """Return whether the input device is connected."""
        return super().available and self._handler.is_monitoring

    @override
    async def async_added_to_hass(self) -> None:
        """Listen for the key and for the device connecting and disconnecting."""
        await super().async_added_to_hass()
        # Until the device connects, go by what it reported when it last did
        if (
            last_state := await self.async_get_last_state()
        ) is not None and ButtonEventType.LONG_PRESS_START in last_state.attributes.get(
            EventEntityCapabilityAttribute.EVENT_TYPES, ()
        ):
            self._attr_event_types = ALL_EVENT_TYPES
        self.async_on_remove(
            self._handler.async_add_key_listener(self._async_handle_key)
        )
        self.async_on_remove(
            self._handler.async_add_connection_listener(
                self._async_handle_connection_change
            )
        )

    @callback
    def _async_handle_connection_change(self) -> None:
        if self._handler.autorepeat:
            self._attr_event_types = ALL_EVENT_TYPES
        elif self._handler.autorepeat is not None:
            self._attr_event_types = PRESS_EVENT_TYPES
        self._held = False
        self.async_write_ha_state()

    @callback
    def _async_handle_key(self, code: int, value: int) -> None:
        if code != self._code:
            return
        if value == KEY_VALUE["key_down"]:
            self._held = False
            event_type = ButtonEventType.PRESS_START
        elif value == KEY_VALUE["key_up"]:
            event_type = (
                ButtonEventType.LONG_PRESS_END
                if self._held
                else ButtonEventType.PRESS_END
            )
            self._held = False
        elif self._held or ButtonEventType.LONG_PRESS_START not in self.event_types:
            # Only the first repeat of a hold starts a long press
            return
        else:
            self._held = True
            event_type = ButtonEventType.LONG_PRESS_START
        self._trigger_event(event_type)
        self.async_write_ha_state()
