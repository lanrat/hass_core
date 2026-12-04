"""Tests for the Keyboard Remote event platform."""

from unittest.mock import MagicMock

import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    mock_restore_cache,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.components.event import (
    ButtonEventType,
    EventEntityCapabilityAttribute,
    EventEntityStateAttribute,
)
from homeassistant.components.keyboard_remote.const import (
    CONF_KEYS,
    EVENT_KEYBOARD_REMOTE_COMMAND_RECEIVED,
    KEY_VALUE,
)
from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .conftest import (
    BTN_A,
    FAKE_DEVICE_NAME,
    FAKE_DEVICE_PATH,
    FAKE_DEVICE_REAL_PATH,
    KEY_A,
    KEY_PLAYPAUSE,
    UNNAMED_KEY,
    FakeInput,
)

KEY_A_ENTITY_ID = "event.test_keyboard_key_a"
KEY_PLAYPAUSE_ENTITY_ID = "event.test_keyboard_key_playpause"

KEY_DOWN = KEY_VALUE["key_down"]
KEY_HOLD = KEY_VALUE["key_hold"]
KEY_UP = KEY_VALUE["key_up"]

PRESS_EVENT_TYPES = [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END]
ALL_EVENT_TYPES = [
    *PRESS_EVENT_TYPES,
    ButtonEventType.LONG_PRESS_START,
    ButtonEventType.LONG_PRESS_END,
]


@pytest.fixture
def mock_config_entry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Select keys of the keyboard to get an event entity."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        options={
            **mock_config_entry.options,
            CONF_KEYS: [str(KEY_A), str(KEY_PLAYPAUSE), str(BTN_A), str(UNNAMED_KEY)],
        },
    )
    return mock_config_entry


@pytest.fixture
def autorepeat() -> bool:
    """Whether the keyboard repeats the events of a held key."""
    return False


@pytest.fixture
async def kbd(
    hass: HomeAssistant,
    fake_input: FakeInput,
    mock_config_entry: MockConfigEntry,
    autorepeat: bool,
) -> MagicMock:
    """Set up the entry with its keyboard connected."""
    kbd = fake_input.add(
        FAKE_DEVICE_REAL_PATH,
        FAKE_DEVICE_NAME,
        link=FAKE_DEVICE_PATH,
        autorepeat=autorepeat,
    )
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await fake_input.settle()
    return kbd


@pytest.mark.parametrize(
    "autorepeat",
    [pytest.param(False, id="no_autorepeat"), pytest.param(True, id="autorepeat")],
)
@pytest.mark.usefixtures("kbd")
async def test_entities(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    """Test each selected key gets an event entity on the keyboard's device."""
    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("autorepeat", "key_events", "expected_event_types"),
    [
        pytest.param(
            False,
            [(KEY_A, KEY_DOWN), (KEY_A, KEY_UP)],
            [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END],
            id="press_and_release",
        ),
        # A device that does not declare its autorepeat has no long presses
        pytest.param(
            False,
            [(KEY_A, KEY_DOWN), (KEY_A, KEY_HOLD), (KEY_A, KEY_HOLD), (KEY_A, KEY_UP)],
            [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END],
            id="undeclared_autorepeat_ignored",
        ),
        pytest.param(
            False,
            [(KEY_PLAYPAUSE, KEY_DOWN), (KEY_PLAYPAUSE, KEY_UP)],
            [],
            id="other_key_ignored",
        ),
        pytest.param(
            True,
            [(KEY_A, KEY_DOWN), (KEY_A, KEY_UP)],
            [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END],
            id="short_press",
        ),
        pytest.param(
            True,
            [(KEY_A, KEY_DOWN), (KEY_A, KEY_HOLD), (KEY_A, KEY_HOLD), (KEY_A, KEY_UP)],
            [
                ButtonEventType.PRESS_START,
                ButtonEventType.LONG_PRESS_START,
                ButtonEventType.LONG_PRESS_END,
            ],
            id="long_press",
        ),
        pytest.param(
            True,
            [
                (KEY_A, KEY_DOWN),
                (KEY_A, KEY_HOLD),
                (KEY_A, KEY_UP),
                (KEY_A, KEY_DOWN),
                (KEY_A, KEY_UP),
            ],
            [
                ButtonEventType.PRESS_START,
                ButtonEventType.LONG_PRESS_START,
                ButtonEventType.LONG_PRESS_END,
                ButtonEventType.PRESS_START,
                ButtonEventType.PRESS_END,
            ],
            id="short_press_after_long_press",
        ),
        # The release of the hold was lost, so the next press starts over
        pytest.param(
            True,
            [(KEY_A, KEY_DOWN), (KEY_A, KEY_HOLD), (KEY_A, KEY_DOWN), (KEY_A, KEY_UP)],
            [
                ButtonEventType.PRESS_START,
                ButtonEventType.LONG_PRESS_START,
                ButtonEventType.PRESS_START,
                ButtonEventType.PRESS_END,
            ],
            id="release_lost_during_long_press",
        ),
        pytest.param(
            True,
            [
                (KEY_A, KEY_DOWN),
                (KEY_PLAYPAUSE, KEY_DOWN),
                (KEY_PLAYPAUSE, KEY_HOLD),
                (KEY_PLAYPAUSE, KEY_UP),
                (KEY_A, KEY_UP),
            ],
            [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END],
            id="other_key_held",
        ),
    ],
)
async def test_key_event_mapping(
    hass: HomeAssistant,
    fake_input: FakeInput,
    kbd: MagicMock,
    key_events: list[tuple[int, int]],
    expected_event_types: list[ButtonEventType],
) -> None:
    """Test key events are mapped to standard button event types."""
    state_changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    for code, value in key_events:
        await fake_input.press(kbd, code, value)

    assert [
        event.data["new_state"].attributes[EventEntityStateAttribute.EVENT_TYPE]
        for event in state_changes
        if event.data["entity_id"] == KEY_A_ENTITY_ID
    ] == expected_event_types


@pytest.mark.parametrize("autorepeat", [True])
async def test_long_press_ends_with_the_connection(
    hass: HomeAssistant, fake_input: FakeInput, kbd: MagicMock
) -> None:
    """Test a key held while the keyboard disconnects is not held afterwards."""
    await fake_input.press(kbd, KEY_A, KEY_DOWN)
    await fake_input.press(kbd, KEY_A, KEY_HOLD)
    await fake_input.unplug(FAKE_DEVICE_REAL_PATH)
    kbd = await fake_input.plug(
        FAKE_DEVICE_REAL_PATH, FAKE_DEVICE_NAME, link=FAKE_DEVICE_PATH, autorepeat=True
    )

    await fake_input.press(kbd, KEY_A, KEY_UP)

    state = hass.states.get(KEY_A_ENTITY_ID)
    assert state is not None
    assert (
        state.attributes[EventEntityStateAttribute.EVENT_TYPE]
        == ButtonEventType.PRESS_END
    )


def _event_types(hass: HomeAssistant) -> list[str]:
    state = hass.states.get(KEY_A_ENTITY_ID)
    assert state is not None
    return state.attributes[EventEntityCapabilityAttribute.EVENT_TYPES]


async def test_event_types_follow_the_connected_device(
    hass: HomeAssistant, fake_input: FakeInput, mock_config_entry: MockConfigEntry
) -> None:
    """Test the long press types are only declared for a device with autorepeat."""
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await fake_input.settle()
    assert _event_types(hass) == PRESS_EVENT_TYPES

    await fake_input.plug(
        FAKE_DEVICE_REAL_PATH, FAKE_DEVICE_NAME, link=FAKE_DEVICE_PATH, autorepeat=True
    )
    assert _event_types(hass) == ALL_EVENT_TYPES

    # What the device last reported stands while it is disconnected
    await fake_input.unplug(FAKE_DEVICE_REAL_PATH)
    assert _event_types(hass) == ALL_EVENT_TYPES

    await fake_input.plug(
        FAKE_DEVICE_REAL_PATH, FAKE_DEVICE_NAME, link=FAKE_DEVICE_PATH
    )
    assert _event_types(hass) == PRESS_EVENT_TYPES


@pytest.mark.parametrize(
    "restored_event_types",
    [
        pytest.param(ALL_EVENT_TYPES, id="autorepeat"),
        pytest.param(PRESS_EVENT_TYPES, id="no_autorepeat"),
    ],
)
async def test_event_types_restored_until_the_device_connects(
    hass: HomeAssistant,
    fake_input: FakeInput,
    mock_config_entry: MockConfigEntry,
    restored_event_types: list[ButtonEventType],
) -> None:
    """Test the event types of a device that is not connected yet are restored."""
    mock_restore_cache(
        hass,
        [
            State(
                KEY_A_ENTITY_ID,
                STATE_UNAVAILABLE,
                {EventEntityCapabilityAttribute.EVENT_TYPES: restored_event_types},
            )
        ],
    )

    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await fake_input.settle()

    assert _event_types(hass) == restored_event_types


async def test_key_types_only_filter_bus_events(
    hass: HomeAssistant, fake_input: FakeInput, kbd: MagicMock
) -> None:
    """Test the key types option leaves the entity's event types alone.

    The entry only listens for key_up, yet the entity reports the press too.
    """
    commands = async_capture_events(hass, EVENT_KEYBOARD_REMOTE_COMMAND_RECEIVED)

    await fake_input.press(kbd, KEY_A, KEY_DOWN)

    assert commands == []
    state = hass.states.get(KEY_A_ENTITY_ID)
    assert state is not None
    assert (
        state.attributes[EventEntityStateAttribute.EVENT_TYPE]
        == ButtonEventType.PRESS_START
    )

    await fake_input.press(kbd, KEY_A, KEY_UP)

    assert [command.data["type"] for command in commands] == ["key_up"]


async def test_available_while_connected(
    hass: HomeAssistant, fake_input: FakeInput, mock_config_entry: MockConfigEntry
) -> None:
    """Test the entities are only available while the keyboard is connected."""
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await fake_input.settle()

    state = hass.states.get(KEY_A_ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE

    await fake_input.plug(
        FAKE_DEVICE_REAL_PATH, FAKE_DEVICE_NAME, link=FAKE_DEVICE_PATH
    )

    state = hass.states.get(KEY_A_ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNKNOWN

    await fake_input.unplug(FAKE_DEVICE_REAL_PATH)

    state = hass.states.get(KEY_A_ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE


@pytest.mark.usefixtures("kbd")
async def test_deselected_key_entity_is_removed(
    hass: HomeAssistant,
    fake_input: FakeInput,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Test deselecting a key in the options removes its entity."""
    assert entity_registry.async_get(KEY_PLAYPAUSE_ENTITY_ID) is not None

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={**mock_config_entry.options, CONF_KEYS: [str(KEY_A)]},
    )
    await fake_input.settle()

    assert entity_registry.async_get(KEY_PLAYPAUSE_ENTITY_ID) is None
    assert hass.states.get(KEY_PLAYPAUSE_ENTITY_ID) is None
    assert hass.states.get(KEY_A_ENTITY_ID) is not None
