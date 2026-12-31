"""The units of the service mileage and of the efficiency (issue 2 of the fork)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockEntityPlatform

from custom_components.nissan_connect import sensor
from custom_components.nissan_connect.const import DOMAIN

TRIPS = SimpleNamespace(total_distance=100, consumed_electricity=20)


def _parts(**more):
    vehicle = MagicMock(vin="VIN", nickname="Leaf", model_name="Leaf", model_year="2026",
                        model_code="X", due_mileage=30000, **more)
    vehicle.session.unique_id = "account"
    vehicle.session.tenant = "nissan"
    coordinator = MagicMock(last_update_success=True, failed_vins=set(),
                            data={"VIN": {"daily": [TRIPS], "monthly": [TRIPS]}})
    return coordinator, vehicle


async def _add(hass, entity, entity_id=None, options=None):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    if entity_id:
        registry = er.async_get(hass)
        registry.async_get_or_create(
            "sensor", DOMAIN, entity.unique_id, config_entry=entry,
            suggested_object_id=entity_id)
        for domain, values in (options or {}).items():
            registry.async_update_entity_options(f"sensor.{entity_id}", domain, values)
    platform = MockEntityPlatform(hass, domain="sensor", platform_name=DOMAIN)
    platform.config_entry = entry
    await platform.async_add_entities([entity])
    await hass.async_block_till_done()
    if hasattr(entity, "_key"):
        entity._handle_coordinator_update()
    else:
        entity.async_write_ha_state()
    return hass.states.get(entity.entity_id)


@pytest.mark.parametrize("imperial, value, unit", [(False, 30000, "km"), (True, 18641, "mi")])
@pytest.mark.parametrize("existing", [None, "old"])
async def test_service_mileage(hass, imperial, value, unit, existing):
    state = await _add(hass, sensor.ServiceMileageSensor(*_parts(), imperial), existing)
    assert state.attributes["unit_of_measurement"] == unit
    assert float(state.state) == pytest.approx(value, abs=1)


@pytest.mark.parametrize("key", ["daily", "monthly"])
@pytest.mark.parametrize("imperial, value, unit", [(False, 5, "km/kWh"), (True, 3.107, "mi/kWh")])
@pytest.mark.parametrize("options", [
    None,
    {"sensor.private": {"suggested_unit_of_measurement": "mi"}},
])
async def test_efficiency(hass, key, imperial, value, unit, options):
    """Also when the sensor was there before as a distance."""
    entity = sensor.EfficiencySensor(*_parts(), key, imperial)
    state = await _add(hass, entity, "old" if options else None, options)
    assert state.attributes["device_class"] == "energy_distance"
    assert state.attributes["unit_of_measurement"] == unit
    assert float(state.state) == pytest.approx(value, abs=0.01)


async def test_the_unit_chosen_by_the_user_comes_first(hass):
    state = await _add(hass, sensor.ServiceMileageSensor(*_parts(), True), "old",
                       {"sensor": {"unit_of_measurement": "m"}})
    assert state.attributes["unit_of_measurement"] == "m"


async def test_efficiency_before_home_assistant_2025_3(hass, monkeypatch):
    monkeypatch.setattr(sensor, "ENERGY_DISTANCE", None)
    state = await _add(hass, sensor.EfficiencySensor(*_parts(), "daily", True))
    assert state.attributes["unit_of_measurement"] == "km/kWh"
    assert float(state.state) == 5


def test_the_class_is_the_one_of_home_assistant():
    assert sensor.ENERGY_DISTANCE is SensorDeviceClass.ENERGY_DISTANCE
