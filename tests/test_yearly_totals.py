"""The totals of the year, added up from the months."""
from datetime import date
from unittest.mock import MagicMock, Mock

import pytest

from custom_components.nissan_connect import sensor
from custom_components.nissan_connect.const import DATA_VEHICLES, DOMAIN
from custom_components.nissan_connect.coordinator import StatisticsCoordinator
from custom_components.nissan_connect.kamereon import Feature, NissanAuthError, Period
from custom_components.nissan_connect.kamereon.kamereon import TripSummary

YEARLY = ("yearly_distance", "yearly_trips", "yearly_duration", "yearly_fuel")


def _month(month, trips, distance, duration=60, fuel=5.0):
    return TripSummary({
        "month": month, "tripsNumber": trips, "distance": distance, "duration": duration,
        "firstTripStart": "2026-01-01T00:00:00Z", "lastTripEnd": "2026-01-01T00:00:00Z",
        "consumedFuel": fuel, "consumedElectricity": 0, "savedElectricity": 0}, "VIN")


@pytest.fixture
def setup(hass, freezer):
    freezer.move_to("2026-03-10 12:00:00+00:00")
    vehicle = MagicMock(vin="VIN", features=[Feature.DRIVING_JOURNEY_HISTORY])
    vehicle.fetch_trips.return_value = []
    hass.data[DOMAIN] = {"account": {DATA_VEHICLES: {"VIN": vehicle}}}
    coordinator = StatisticsCoordinator(hass, {"email": "account"})

    def answer(months):
        def fetch(period, start=None, end=None):
            if start is None:
                return []
            assert (period, start, end) == (Period.MONTHLY, date(2026, 1, 1), date(2026, 3, 10))
            if isinstance(months, Exception):
                raise months
            return months
        vehicle.fetch_trip_histories.side_effect = fetch
    return vehicle, coordinator, answer


async def _values(vehicle, coordinator):
    await coordinator.async_refresh()
    mock = MagicMock(data={DOMAIN: {"account": {
        DATA_VEHICLES: {"VIN": vehicle}, "coordinator_fetch": MagicMock(),
        "coordinator_statistics": coordinator}}})
    add = MagicMock()
    await sensor.async_setup_entry(mock, MagicMock(data={"email": "account"}), add)
    found = {}
    for entity in (e for call in add.call_args_list for e in call[0][0]):
        if entity.translation_key in YEARLY:
            entity.async_write_ha_state = Mock()
            entity._handle_coordinator_update()
            found[entity.translation_key] = entity.native_value
    return tuple(found[key] for key in YEARLY)


async def test_the_months_are_added_up(setup):
    """With two users the fuller summary counts, and last year does not."""
    vehicle, coordinator, answer = setup
    answer([_month("202512", 50, 900.0), _month("202601", 10, 100.0), _month("202601", 4, 30.0),
            _month("202602", 20, 250.5, 120, 12.5), _month("202603", 5, 40.0)])

    assert await _values(vehicle, coordinator) == (390.5, 35, 240, 22.5)


async def test_no_trips_yet_is_zero(setup):
    vehicle, coordinator, answer = setup
    answer([])

    assert await _values(vehicle, coordinator) == (0, 0, 0, 0)


async def test_a_month_without_fuel_makes_only_the_fuel_unknown(setup):
    vehicle, coordinator, answer = setup
    answer([_month("202601", 10, 100.0), _month("202602", 20, 200.0, fuel=None)])

    assert await _values(vehicle, coordinator) == (300.0, 30, 120, None)


async def test_a_failure_keeps_the_other_totals(setup):
    vehicle, coordinator, answer = setup
    answer(ValueError("HTTP 500"))

    assert await _values(vehicle, coordinator) == (None,) * 4
    assert coordinator.last_update_success and not coordinator.failed_vins
    assert coordinator.data["VIN"]["monthly"] == []


async def test_a_login_error_is_not_hidden(setup):
    vehicle, coordinator, answer = setup
    answer(NissanAuthError("Invalid credentials"))

    await coordinator.async_refresh()

    assert not coordinator.last_update_success
