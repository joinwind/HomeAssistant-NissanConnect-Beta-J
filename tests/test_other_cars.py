"""The battery and fuel data of cars other than the one this fork runs on.

The answers have the shape reported by the owners in the issues and pull
requests of dan-r/HomeAssistant-NissanConnect, with made up values.
"""
from unittest.mock import MagicMock

import pytest

from custom_components.nissan_connect import binary_sensor, sensor
from custom_components.nissan_connect.kamereon import (
    ChargingSpeed,
    ChargingStatus,
    NCISession,
    PluggedStatus,
)

BFF = "https://nci-bff-web-prod.apps.eu2.kamereon.io/bff-web/"
CAR = "https://alliance-platform-caradapter-prod.apps.eu2.kamereon.io/car-adapter/"
USER = ("https://alliance-platform-usersadapter-prod.apps.eu2.kamereon.io/"
        "user-adapter/v1/users/current")
NOT_SERVED = {"status_code": 501, "json": {"errors": [{"code": "501"}]}}
BROKEN = {"status_code": 500, "json": {"errors": [{"code": "500"}]}}
RENUMBERED = (420, 874, 875, 883, 886, 891)

LEAF_2026 = {"modelName": "Leaf", "modelCode": "ZE2", "iceEvFlag": "EV",
             "canGeneration": "C1A_HS EVO", "services": RENUMBERED}
LEAF_2022 = {"modelName": "Leaf", "modelCode": "ZE1", "iceEvFlag": "EV",
             "canGeneration": "GEN3", "services": (319,)}
MICRA = {"modelName": "MICRA", "canGeneration": "C1A_HS EVO", "services": (12, 319, 366)}
ARIYA = {"modelName": "ARIYA", "services": (319,)}
TOWNSTAR_EV = {"modelName": "TOWNSTAR", "iceEvFlag": "EV", "services": (12, 319)}
TOWNSTAR = {"modelName": "TOWNSTAR", "iceEvFlag": "ICE", "services": (12,)}
# Nissan calls the e-POWER a petrol car
QASHQAI = {"modelName": "QASHQAI", "iceEvFlag": "ICE", "energy": "GASOLINE",
           "canGeneration": "C1A_HS EVO", "services": RENUMBERED}


def _car(requests_mock, car):
    requests_mock.get(USER, json={"userId": "test-user"})
    requests_mock.get(f"{BFF}v5/users/test-user/cars", json={"data": [{
        **car, "vin": "test-vin",
        "services": [{"id": s, "activationState": "ACTIVATED"} for s in car["services"]]}]})
    session = NCISession(region="EU")
    session._install_kamereon_token({
        "access_token": "token", "token_type": "Bearer", "expires_in": 1800})
    return session.fetch_vehicles()[0]


def _battery(requests_mock, **answers):
    """Mock each version, not served unless given. Return the order of use."""
    used = []

    def answer(version, reply):
        def reply_with(request, context):
            used.append(version)
            context.status_code = reply.get("status_code", 200)
            return reply["json"]
        return reply_with

    for version, base in (("v1", CAR), ("v2", CAR), ("v3", BFF)):
        reply = answers.get(version, NOT_SERVED)
        if "json" not in reply:
            reply = {"json": {"data": {"attributes": reply}}}
        requests_mock.get(f"{base}{version}/cars/TEST-VIN/battery-status",
                          json=answer(version, reply))
    return used


async def _entities(vehicle):
    hass = MagicMock(data={"nissan_connect": {"account": {
        "vehicles": {vehicle.vin: vehicle}, "coordinator_fetch": MagicMock(),
        "coordinator_statistics": MagicMock()}}})
    add = MagicMock()
    for platform in (sensor, binary_sensor):
        await platform.async_setup_entry(hass, MagicMock(data={"email": "account"}), add)
    return {e.translation_key: e for call in add.call_args_list for e in call[0][0]}


@pytest.mark.parametrize("car, version", [
    (LEAF_2026, "v3"), (LEAF_2022, "v1"), (MICRA, "v3"), (ARIYA, "v3"),
    (TOWNSTAR_EV, "v2"), (TOWNSTAR, "v1"), (QASHQAI, "v1")])
def test_each_car_starts_from_its_version(requests_mock, car, version):
    vehicle = _car(requests_mock, car)
    used = _battery(requests_mock, **{version: {"batteryLevel": 60, "rangeHvacOn": 300}})

    vehicle.fetch_battery_status()

    assert used == [version]
    assert vehicle.range_hvac_on == 300
    assert vehicle.battery_level == 60


async def test_leaf_2026_is_an_electric_car(requests_mock):
    """No battery number in its list, and v1 answers zeros without an error."""
    vehicle = _car(requests_mock, LEAF_2026)
    _battery(requests_mock, v1={"rangeHvacOn": 0}, v3={
        "batteryLevel": 69, "batteryAutonomy": 364, "chargingRemainingTime": 0,
        "chargingStatus": 1, "plugStatus": 1})
    requests_mock.get(f"{CAR}v1/cars/TEST-VIN/cockpit", json={"data": {"attributes": {
        "fuelAutonomy": 0, "fuelQuantity": 0.0, "fuelLevel": 0, "totalMileage": 88}}})

    vehicle.fetch_battery_status()
    vehicle.fetch_cockpit()
    entities = await _entities(vehicle)

    assert entities["battery_level"].state == 69
    assert entities["range_ac_on"].native_value == 364
    assert entities["charge_time_adaptive"].native_value == 0
    assert entities["charging"].is_on is True
    assert entities["plugged"].is_on is True
    assert "odometer" in entities
    assert not [key for key in entities if "fuel" in key]


def test_an_unlisted_battery_that_fails_does_not_stop_the_rest(requests_mock):
    vehicle = _car(requests_mock, LEAF_2026)
    used = _battery(requests_mock, v3=BROKEN)

    for _ in range(5):
        vehicle.fetch_battery_status()

    assert used == ["v3"] * 5  # a failure is not a reason to try another version


def test_the_next_version_is_used_and_remembered(requests_mock):
    vehicle = _car(requests_mock, LEAF_2022)
    used = _battery(requests_mock, v2={"stateOfCharge": 40, "batteryAutonomy": 120,
                                       "timestamp": "2026-01-01T10:00:00Z"})

    vehicle.fetch_battery_status()
    vehicle.fetch_battery_status()

    assert used == ["v1", "v2", "v2"]
    assert vehicle.battery_level == 40
    assert vehicle.battery_status_last_updated.hour == 10


def test_a_missing_version_without_json_is_skipped(requests_mock):
    vehicle = _car(requests_mock, LEAF_2022)
    _battery(requests_mock, v2={"batteryLevel": 40})
    requests_mock.get(f"{CAR}v1/cars/TEST-VIN/battery-status", status_code=404, text="Not found")

    vehicle.fetch_battery_status()

    assert vehicle.battery_level == 40


def test_a_flat_battery_is_zero(requests_mock):
    vehicle = _car(requests_mock, MICRA)
    _battery(requests_mock, v3={"batteryLevel": 0, "batteryAutonomy": 0, "chargingRemainingTime": 0})

    vehicle.fetch_battery_status()

    assert vehicle.battery_level == 0
    assert vehicle.range_hvac_on == 0
    assert vehicle.charge_time_required_to_full[ChargingSpeed.ADAPTIVE] == 0


@pytest.mark.parametrize("car, version, key", [
    (MICRA, "v3", "chargingStatus"), (LEAF_2022, "v1", "chargeStatus")])
def test_an_unclear_charging_code_is_unknown(requests_mock, car, version, key):
    """0.3 must not leave the sensor at the previous "charging"."""
    vehicle = _car(requests_mock, car)
    _battery(requests_mock, **{version: {key: 1.0, "plugStatus": 1}})
    vehicle.fetch_battery_status()
    assert vehicle.charging is ChargingStatus.CHARGING

    _battery(requests_mock, **{version: {key: 0.3, "plugStatus": 1}})
    vehicle.fetch_battery_status()

    assert vehicle.charging is None
    assert vehicle.charging_status_raw == 0.3
    assert vehicle.plugged_in is PluggedStatus.PLUGGED


def test_an_e_power_is_not_an_electric_car(requests_mock):
    vehicle = _car(requests_mock, QASHQAI)

    assert vehicle.is_electric is False
    assert "BATTERY_STATUS" not in [f.name for f in vehicle.features]


@pytest.mark.parametrize("cockpit, litres", [
    ({"fuelAutonomy": 300, "fuelQuantity": 0.0}, None),
    ({"fuelAutonomy": 300, "fuelQuantity": 21.5}, 21.5),
    ({"fuelAutonomy": 0, "fuelQuantity": 0.0}, 0.0),
    ({"fuelQuantity": 0.0}, 0.0)])
def test_zero_litres_with_range_left_is_unknown(requests_mock, cockpit, litres):
    vehicle = _car(requests_mock, TOWNSTAR)
    requests_mock.get(f"{CAR}v1/cars/TEST-VIN/cockpit", json={"data": {
        "attributes": {**cockpit, "totalMileage": 1000}}})

    vehicle.fetch_cockpit()

    assert vehicle.fuel_quantity == litres


async def test_leaf_2026_has_no_engine_oil_sensors(requests_mock):
    """65534 km is "no value", and Nissan adds it to the odometer (issue 2 of the fork)."""
    vehicle = _car(requests_mock, LEAF_2026)
    requests_mock.get(f"{CAR}v1/cars/TEST-VIN/cockpit", json={"data": {"attributes": {
        "totalMileage": 4953, "engineOilDrainingRange": 65534, "dueMileage": 70487}}})

    vehicle.fetch_cockpit()
    entities = await _entities(vehicle)

    assert "engine_oil_range" not in entities
    assert "service_mileage" not in entities
    assert "odometer" in entities
    assert vehicle.total_mileage == 4953


@pytest.mark.parametrize("cockpit, oil, due", [
    ({"totalMileage": 1000, "engineOilDrainingRange": 18575, "dueMileage": 19575}, 18575, 19575),
    ({"totalMileage": 90000, "engineOilDrainingRange": 10000, "dueMileage": 100000}, 10000, 100000),
    ({"totalMileage": 1000, "engineOilDrainingRange": 65535, "dueMileage": 66535}, None, None),
    ({"totalMileage": 1000, "dueMileage": 66534}, None, None),
    ({"dueMileage": 100000}, None, 100000),
    ({"totalMileage": 1000, "engineOilDrainingRange": 0, "dueMileage": 1000}, 0, 1000),
    ({"totalMileage": 1000}, None, None)])
def test_only_a_real_service_distance_is_kept(requests_mock, cockpit, oil, due):
    vehicle = _car(requests_mock, QASHQAI)
    requests_mock.get(f"{CAR}v1/cars/TEST-VIN/cockpit", json={"data": {"attributes": cockpit}})

    vehicle.fetch_cockpit()

    assert (vehicle.engine_oil_range, vehicle.due_mileage) == (oil, due)
