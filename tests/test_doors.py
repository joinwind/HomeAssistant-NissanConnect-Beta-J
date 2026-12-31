from unittest.mock import MagicMock

import pytest

from custom_components.nissan_connect.binary_sensor import (
    DoorEntity,
    HazardLampsEntity,
    async_setup_entry,
)
from custom_components.nissan_connect.kamereon import Door, LockStatus, NCISession

BFF_BASE_URL = "https://nci-bff-web-prod.apps.eu2.kamereon.io/bff-web/"
CAR_BASE_URL = (
    "https://alliance-platform-caradapter-prod.apps.eu2.kamereon.io/car-adapter/"
)
CLOSED = {
    "doorStatusFrontLeft": "closed", "doorStatusFrontRight": "closed",
    "doorStatusRearLeft": "closed", "doorStatusRearRight": "closed",
    "hatchStatus": "closed",
}


def _vehicle(requests_mock):
    """A vehicle whose session is already authenticated."""
    requests_mock.get(
        "https://alliance-platform-usersadapter-prod.apps.eu2.kamereon.io/"
        "user-adapter/v1/users/current",
        json={"userId": "test-user"})
    requests_mock.get(f"{BFF_BASE_URL}v5/users/test-user/cars", json={"data": [{
        "vin": "test-vin", "modelName": "QASHQAI",
        "services": [{"id": "2021", "activationState": "ACTIVATED"}]}]})
    session = NCISession(region="EU")
    session._install_kamereon_token({
        "access_token": "kamereon-access-token",
        "token_type": "Bearer", "expires_in": 1800})
    return session.fetch_vehicles()[0]


def _fetch(requests_mock, vehicle, attributes):
    requests_mock.get(f"{CAR_BASE_URL}v1/cars/TEST-VIN/lock-status", json={"data": {
        "attributes": {"lockStatus": "locked",
                       "lastUpdateTime": "2026-12-31T10:04:17Z", **attributes}}})
    vehicle.fetch_lock_status()


@pytest.mark.parametrize("field, door", [
    ("doorStatusFrontLeft", Door.FRONT_LEFT), ("doorStatusFrontRight", Door.FRONT_RIGHT),
    ("doorStatusRearLeft", Door.REAR_LEFT), ("doorStatusRearRight", Door.REAR_RIGHT),
    ("hatchStatus", Door.HATCH)])
def test_only_the_open_door_is_open(requests_mock, field, door):
    vehicle = _vehicle(requests_mock)

    _fetch(requests_mock, vehicle, {**CLOSED, field: "open"})

    assert [d for d, s in vehicle.door_status.items() if s is LockStatus.OPEN] == [door]


def test_a_door_that_is_not_reported_is_unknown(requests_mock):
    vehicle = _vehicle(requests_mock)
    _fetch(requests_mock, vehicle, CLOSED)

    _fetch(requests_mock, vehicle, {"doorStatusFrontLeft": "closed", "hatchStatus": None})

    assert vehicle.door_status[Door.FRONT_LEFT] is LockStatus.CLOSED
    assert vehicle.door_status[Door.REAR_LEFT] is None
    assert vehicle.door_status[Door.HATCH] is None


def test_an_unexpected_value_does_not_lose_the_lock_status(requests_mock):
    vehicle = _vehicle(requests_mock)

    _fetch(requests_mock, vehicle, {**CLOSED, "hatchStatus": "invalid"})

    assert vehicle.door_status[Door.HATCH] is None
    assert vehicle.lock_status is LockStatus.LOCKED


@pytest.mark.parametrize("door, key", [
    (Door.FRONT_LEFT, "front_left_door"), (Door.HATCH, "hatch")])
@pytest.mark.parametrize("status, expected", [
    (LockStatus.OPEN, True), (LockStatus.CLOSED, False), (None, None)])
def test_door_entity(door, key, status, expected):
    entity = DoorEntity(MagicMock(), MagicMock(door_status={door: status}), door)

    assert entity.is_on is expected
    assert entity.translation_key == key


async def test_entities_are_created_only_for_reported_doors(requests_mock):
    vehicle = _vehicle(requests_mock)
    _fetch(requests_mock, vehicle, {"doorStatusFrontLeft": "closed", "hatchStatus": "open"})
    hass = MagicMock(data={"nissan_connect": {"account": {
        "vehicles": {vehicle.vin: vehicle}, "coordinator_fetch": MagicMock()}}})
    add = MagicMock()

    await async_setup_entry(hass, MagicMock(data={"email": "account"}), add)

    keys = [e.translation_key for e in add.call_args[0][0] if isinstance(e, DoorEntity)]
    assert sorted(keys) == ["front_left_door", "hatch"]


@pytest.mark.parametrize("value, expected", [
    ("on", True), ("off", False), ("invalid", None), (None, None)])
def test_hazard_lamps_are_read_from_the_lock_status(requests_mock, value, expected):
    vehicle = _vehicle(requests_mock)

    _fetch(requests_mock, vehicle, {"hazardLampStatus": value} if value else {})

    assert HazardLampsEntity(MagicMock(), vehicle).is_on is expected


@pytest.mark.parametrize("value, created", [("off", 1), ("invalid", 0), (None, 0)])
async def test_hazard_lamps_are_created_only_when_reported(requests_mock, value, created):
    vehicle = _vehicle(requests_mock)
    _fetch(requests_mock, vehicle, {"hazardLampStatus": value})
    hass = MagicMock(data={"nissan_connect": {"account": {
        "vehicles": {vehicle.vin: vehicle}, "coordinator_fetch": MagicMock()}}})
    add = MagicMock()

    await async_setup_entry(hass, MagicMock(data={"email": "account"}), add)

    assert len([e for e in add.call_args[0][0] if isinstance(e, HazardLampsEntity)]) == created
