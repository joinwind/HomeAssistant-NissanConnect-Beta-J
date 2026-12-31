from unittest.mock import MagicMock, patch

import pytest
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from custom_components.nissan_connect import binary_sensor, sensor
from custom_components.nissan_connect.kamereon import (
    ChargingStatus,
    Door,
    LockStatus,
    NCISession,
    PluggedStatus,
)

BFF_BASE_URL = "https://nci-bff-web-prod.apps.eu2.kamereon.io/bff-web/"
CAR_BASE_URL = (
    "https://alliance-platform-caradapter-prod.apps.eu2.kamereon.io/car-adapter/"
)


def _vehicle(requests_mock, services=("886",)):
    """A vehicle whose session is already authenticated."""
    requests_mock.get(
        "https://alliance-platform-usersadapter-prod.apps.eu2.kamereon.io/"
        "user-adapter/v1/users/current",
        json={"userId": "test-user"})
    requests_mock.get(f"{BFF_BASE_URL}v5/users/test-user/cars", json={"data": [{
        "vin": "test-vin", "modelName": "QASHQAI",
        "services": [{"id": s, "activationState": "ACTIVATED"} for s in services]
        + [{"id": 999, "activationState": "DEACTIVATED"}]}]})
    session = NCISession(region="EU")
    session._install_kamereon_token({
        "access_token": "kamereon-access-token",
        "token_type": "Bearer", "expires_in": 1800})
    return session.fetch_vehicles()[0]


@pytest.fixture
def coordinator(hass):
    async def update():
        return True

    return DataUpdateCoordinator(
        hass, MagicMock(), config_entry=None, name="test", update_method=update)


async def _setup(platform, vehicle, coordinator):
    hass = MagicMock(data={"nissan_connect": {"account": {
        "vehicles": {vehicle.vin: vehicle}, "coordinator_fetch": coordinator,
        "coordinator_statistics": MagicMock()}}})
    entry, add = MagicMock(data={"email": "account"}), MagicMock()
    await platform.async_setup_entry(hass, entry, add)
    return entry, add


def _keys(add):
    return [e.translation_key for call in add.call_args_list for e in call[0][0]]


async def test_a_door_that_arrives_later_is_added_once(requests_mock, coordinator):
    """The read of the doors failed while Home Assistant was starting."""
    vehicle = _vehicle(requests_mock)
    entry, add = await _setup(binary_sensor, vehicle, coordinator)
    assert "hatch" not in _keys(add)

    vehicle.door_status[Door.HATCH] = LockStatus.CLOSED
    coordinator.async_set_updated_data(True)
    coordinator.async_set_updated_data(True)

    assert _keys(add).count("hatch") == 1
    assert _keys(add).count("doors_locked") == 1
    entry.async_on_unload.call_args[0][0]()  # stop listening


async def test_sensors_that_arrive_later_are_added_once(requests_mock, coordinator):
    vehicle = _vehicle(requests_mock)
    entry, add = await _setup(sensor, vehicle, coordinator)
    before = _keys(add)
    assert "odometer" in before

    vehicle.fuel_autonomy = 300
    vehicle.tyre_pressures = {"fl": 2.5, "fr": 2.5, "rl": 2.5, "rr": 2.5}
    coordinator.async_set_updated_data(True)
    coordinator.async_set_updated_data(True)

    added = _keys(add)[len(before):]
    assert len(added) == 5
    assert len(set(added)) == 5
    entry.async_on_unload.call_args[0][0]()


async def test_nothing_is_added_after_the_unload(requests_mock, coordinator):
    vehicle = _vehicle(requests_mock)
    entry, add = await _setup(binary_sensor, vehicle, coordinator)
    entry.async_on_unload.call_args[0][0]()
    calls = add.call_count

    vehicle.engine_hood = "closed"
    coordinator.async_set_updated_data(True)

    assert add.call_count == calls


def test_only_active_services_without_a_use_are_reported(requests_mock):
    vehicle = _vehicle(requests_mock, services=("886", "883", "884", "2021", "871"))

    assert vehicle.unknown_service_ids == ["871"]


@pytest.mark.parametrize("body, charging, plugged", [
    ({}, None, None),
    ({"chargeStatus": 1.0, "plugStatus": 1}, ChargingStatus.CHARGING, PluggedStatus.PLUGGED),
    ({"chargeStatus": 0, "plugStatus": 0}, ChargingStatus.NOT_CHARGING, PluggedStatus.NOT_PLUGGED)])
def test_a_missing_charge_status_is_unknown(requests_mock, body, charging, plugged):
    vehicle = _vehicle(requests_mock, services=("319",))
    assert vehicle.charging is None
    requests_mock.get(f"{CAR_BASE_URL}v1/cars/TEST-VIN/battery-status", json={"data": {
        "attributes": {"batteryLevel": 50, "rangeHvacOn": 100, **body}}})

    with patch("custom_components.nissan_connect.kamereon.kamereon.time.sleep"):
        vehicle.fetch_battery_status()

    assert vehicle.charging is charging
    assert vehicle.plugged_in is plugged
