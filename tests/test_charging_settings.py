"""Charge limit and schedules of the electric cars, read only.

The paths and the names of the fields come from the app. No Nissan has
confirmed them yet: the values below are made up.
"""
import json
from unittest.mock import MagicMock

import pytest

from custom_components.nissan_connect.diagnostics import (
    TO_REDACT, _vehicle_diagnostics, async_redact_data)
from custom_components.nissan_connect.sensor import ChargeLimitSensor, ChargeSchedulesSensor

from .test_micra import BFF_BASE_URL, CAR_BASE_URL, _micra

LIMIT_URL = f"{BFF_BASE_URL}v1/cars/TEST-VIN/minimum-charge-limit"
EV_SETTINGS_URL = f"{CAR_BASE_URL}v1/cars/TEST-VIN/ev/settings"
CHARGING_SETTINGS_URL = f"{CAR_BASE_URL}v1/cars/TEST-VIN/charging-settings"

FORBIDDEN = {"errors": [{"status": "Forbidden", "code": "403", "title": "security.access"}]}
LIMIT = {"type": "Car", "id": "TEST-VIN", "notificationTarget": 60, "stopChargingTarget": 80}
PROGRAMS = {
    "lastSettingsUpdateTimestamp": "2026-01-01T10:00:00Z",
    "chargeModeRq": "SCHEDULED",
    "programs": [
        {"programType": "CHARGE", "programActivationStatus": True, "programDepartureTime": "07:30",
         "programActivationMonday": True, "programActivationFriday": True,
         "programActivationSunday": False},
        {"programType": "PRECONDITIONING", "programActivationStatus": False,
         "programDepartureTime": "09:00"},
    ]}
SCHEDULES = {"data": {"type": "Car", "id": "TEST-VIN", "attributes": {
    "mode": "scheduled",
    "schedules": [
        {"id": 1, "activated": True, "monday": {"startTime": "T22:30Z", "duration": 420}},
        {"id": 2, "activated": False},
    ]}}}


def _electric(requests_mock, limit=None, ev=None, charging=None):
    vehicle = _micra(requests_mock)
    for url, answer in ((LIMIT_URL, limit), (EV_SETTINGS_URL, ev), (CHARGING_SETTINGS_URL, charging)):
        if answer is None:
            requests_mock.get(url, json=FORBIDDEN, status_code=403)
        else:
            requests_mock.get(url, json=answer)
    return vehicle


def _count(requests_mock, url):
    return sum(r.url.lower() == url.lower() for r in requests_mock.request_history)


@pytest.mark.parametrize("answer", [
    LIMIT, {"data": LIMIT}, {"data": {"type": "Car", "attributes": {"stopChargingTarget": 80}}}])
def test_charge_limit(requests_mock, answer):
    vehicle = _electric(requests_mock, limit=answer)
    vehicle.fetch_charge_limit()
    assert vehicle.charge_limit == 80
    assert ChargeLimitSensor(MagicMock(), vehicle).native_value == 80


@pytest.mark.parametrize("value", [None, 0, 101, "80", True])
def test_a_strange_charge_limit_is_unknown(requests_mock, value):
    vehicle = _electric(requests_mock, limit={"stopChargingTarget": value})
    vehicle.fetch_charge_limit()
    assert vehicle.charge_limit is None


def test_programs_by_departure_time(requests_mock):
    vehicle = _electric(requests_mock, ev=PROGRAMS)
    vehicle.fetch_charge_schedules()
    assert vehicle.charge_mode == "SCHEDULED"
    assert vehicle.charge_schedules == [
        {"active": True, "type": "CHARGE", "departure": "07:30", "days": ["monday", "friday"]},
        {"active": False, "type": "PRECONDITIONING", "departure": "09:00", "days": []}]
    assert _count(requests_mock, CHARGING_SETTINGS_URL) == 0
    sensor = ChargeSchedulesSensor(MagicMock(), vehicle)
    assert sensor.native_value == 1
    assert sensor.extra_state_attributes["mode"] == "SCHEDULED"


def test_schedules_by_day_when_the_first_address_is_refused(requests_mock):
    vehicle = _electric(requests_mock, charging=SCHEDULES)
    vehicle.fetch_charge_schedules()
    assert vehicle.charge_mode == "scheduled"
    assert vehicle.charge_schedules == [
        {"active": True, "days": {"monday": {"start": "T22:30Z", "duration": 420}}},
        {"active": False, "days": {}}]


def test_a_refusal_is_asked_once_and_hides_nothing_else(requests_mock):
    vehicle = _electric(requests_mock)
    vehicle.fetch_all()
    vehicle.fetch_all()
    for url in (LIMIT_URL, EV_SETTINGS_URL, CHARGING_SETTINGS_URL):
        assert _count(requests_mock, url) == 1
    assert vehicle.charge_limit is None and vehicle.charge_schedules is None
    assert vehicle.battery_level == 57
    assert vehicle.total_mileage == 12345.0


@pytest.mark.parametrize("answer", [
    {"json": {"errors": [{"code": "501"}]}}, {"status_code": 404, "text": "<html>"}])
def test_other_refusals(requests_mock, answer):
    vehicle = _electric(requests_mock)
    requests_mock.get(LIMIT_URL, **answer)
    vehicle.fetch_charge_limit()
    vehicle.fetch_charge_limit()
    assert _count(requests_mock, LIMIT_URL) == 1


def test_a_temporary_error_keeps_the_value_and_is_retried(requests_mock):
    vehicle = _electric(requests_mock, limit=LIMIT)
    vehicle.fetch_charge_limit()
    requests_mock.get(LIMIT_URL, status_code=503, text="busy")
    vehicle.fetch_charge_limit()
    assert vehicle.charge_limit == 80
    requests_mock.get(LIMIT_URL, json={"stopChargingTarget": 90})
    vehicle.fetch_charge_limit()
    assert vehicle.charge_limit == 90


def test_a_car_without_a_battery_is_not_asked(requests_mock):
    vehicle = _electric(requests_mock, limit=LIMIT, ev=PROGRAMS)
    vehicle.features = []
    vehicle.fetch_charge_limit()
    vehicle.fetch_charge_schedules()
    assert vehicle.charging_reads == {}
    assert _count(requests_mock, LIMIT_URL) == _count(requests_mock, EV_SETTINGS_URL) == 0


def test_diagnostics_show_the_fields_and_not_the_habits(requests_mock):
    vehicle = _electric(requests_mock, limit={"data": LIMIT}, ev=PROGRAMS)
    vehicle.fetch_charge_limit()
    vehicle.fetch_charge_schedules()
    data = async_redact_data(_vehicle_diagnostics(vehicle), TO_REDACT)
    assert data["charging_reads"]["minimum-charge-limit"]["fields"]["stopChargingTarget"] == "int"
    assert data["charging_reads"]["ev/settings"]["fields"]["programs"][0]["programDepartureTime"] == "str"
    text = json.dumps(data)
    assert "07:30" not in text
    assert "TEST-VIN" not in text
