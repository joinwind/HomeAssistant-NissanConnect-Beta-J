"""The list of single trips and the sensor made from it."""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from custom_components.nissan_connect.const import DATA_VEHICLES, DOMAIN
from custom_components.nissan_connect.coordinator import StatisticsCoordinator
from custom_components.nissan_connect.kamereon import Feature
from custom_components.nissan_connect.sensor import LastTripSensor

from .test_kamereon import CAR_BASE_URL, _vehicle

URL = f"{CAR_BASE_URL}v1/cars/TEST-VIN/trips"
JOURNEYS = [
    {"endDate": "2026-01-02T18:00:00Z", "distance": 5.5},
    {"endDate": "2026-01-01T08:00:00Z", "distance": 10.25},
]
END = datetime(2026, 1, 2, 18, tzinfo=timezone.utc)


@pytest.mark.parametrize("body", [
    {"journeys": JOURNEYS}, {"data": {"attributes": {"journeys": JOURNEYS}}},
])
def test_trips_are_sorted(requests_mock, body):
    vehicle = _vehicle(requests_mock)
    request = requests_mock.get(URL, json=body)

    trips = vehicle.fetch_trips(date(2025, 12, 25), date(2026, 1, 2))

    assert [t["distance"] for t in trips] == [10.25, 5.5]
    assert trips[-1]["end"] == END
    assert request.last_request.qs == {"start": ["20251225"], "end": ["20260102"]}


@pytest.mark.parametrize("answer", [
    {"status_code": 403, "json": {"journeys": []}},
    {"json": {"errors": [{"code": "x"}]}},
    {"json": {"journeys": None}},
])
def test_bad_trip_lists_are_rejected(requests_mock, answer):
    vehicle = _vehicle(requests_mock)
    requests_mock.get(URL, **answer)

    with pytest.raises(ValueError):
        vehicle.fetch_trips(date(2026, 1, 1), date(2026, 1, 2))


def _setup(hass):
    vehicle = Mock(vin="VIN", features=[Feature.DRIVING_JOURNEY_HISTORY])
    vehicle.fetch_trip_histories.return_value = []
    hass.data[DOMAIN] = {"account": {DATA_VEHICLES: {vehicle.vin: vehicle}}}
    coordinator = StatisticsCoordinator(hass, {"email": "account"})
    return vehicle, coordinator, LastTripSensor(coordinator, vehicle)


async def test_sensor_shows_the_latest_trip(hass):
    vehicle, coordinator, sensor = _setup(hass)
    vehicle.fetch_trips.return_value = [
        {"end": datetime(2026, 1, 1, 8, tzinfo=timezone.utc), "distance": 10.25},
        {"end": END, "distance": 5.5},
    ]
    assert sensor.native_value is None

    await coordinator.async_refresh()

    assert sensor.native_value == END
    assert sensor.extra_state_attributes["distance"] == 5.5
    assert sensor.extra_state_attributes["recent"][0] == {"end": "2026-01-01T08:00:00+00:00", "distance": 10.25}


async def test_totals_survive_without_a_trip_list(hass):
    vehicle, coordinator, sensor = _setup(hass)
    vehicle.fetch_trips.side_effect = ValueError("HTTP 404")

    await coordinator.async_refresh()

    assert coordinator.last_update_success and not coordinator.failed_vins
    assert coordinator.data["VIN"] == {"daily": [], "monthly": [], "yearly": []}
    assert sensor.native_value is None


async def test_the_fuller_summary_of_a_day_is_used(hass, freezer):
    freezer.move_to("2026-01-02 12:00:00+00:00")
    vehicle, coordinator, _ = _setup(hass)
    day = date(2026, 1, 2)
    partial, full = (SimpleNamespace(start=day, end=day, trip_count=n) for n in (2, 4))
    vehicle.fetch_trip_histories.side_effect = lambda p, *dates: [partial, full] if p.value == 0 else []

    await coordinator.async_refresh()

    assert coordinator.data["VIN"]["daily"] == [full]
