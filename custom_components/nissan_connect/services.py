"""Actions to set and remove the limits of the MyNISSAN app."""
from datetime import datetime
from functools import partial

import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.util import dt as dt_util

from .const import DATA_COORDINATOR_FETCH, DATA_VEHICLES, DOMAIN
from .kamereon import NissanAuthError, redact_vin

REPEAT = {
    "once_per_trip": "oneTimePerTrip", "every_day": "day", "monday": "monday", "tuesday": "tuesday",
    "wednesday": "wednesday", "thursday": "thursday", "friday": "friday", "saturday": "saturday",
    "sunday": "sunday",
}

COMMON = {
    vol.Optional("device_id"): cv.string,
    vol.Optional("number", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
}
SETTINGS = {
    **COMMON,
    vol.Optional("enabled", default=True): cv.boolean,
    vol.Optional("repeat"): vol.In(REPEAT),
}


def _speed(value):
    """The app offers 5 to 200 km/h, in steps of 5."""
    speed = vol.All(vol.Coerce(int), vol.Range(min=5, max=200))(value)
    if speed % 5:
        raise vol.Invalid("the speed must be a multiple of 5")
    return speed


def _utc(value):
    """Nissan wants the time in UTC, such as 19:38Z."""
    local = datetime.combine(dt_util.now().date(), value, dt_util.get_default_time_zone())
    return dt_util.as_utc(local).strftime("%H:%MZ")


def _speed_parameters(hass, data):
    return {"speedLimit": data["speed"]}


def _curfew_parameters(hass, data):
    if data["allowed_from"] == data["allowed_to"]:
        raise ServiceValidationError("The two times must be different")
    return {"beginTime": _utc(data["allowed_from"]), "endTime": _utc(data["allowed_to"])}


def _area_parameters(hass, data):
    zone = hass.states.get(data["zone"])
    if zone is None or "latitude" not in zone.attributes:
        raise ServiceValidationError(f"{data['zone']} is not a zone with a position")
    latitude, longitude = zone.attributes["latitude"], zone.attributes["longitude"]
    return {
        "type": "circle",
        "inclusive": data["alert_when"] == "outside",
        "firstLatitude": float(latitude),
        "firstLatitudeMode": "north" if latitude >= 0 else "south",
        "firstLongitude": float(longitude),
        "firstLongitudeMode": "east" if longitude >= 0 else "west",
        "firstLocationType": "wgs84",
        "firstAddress": zone.name,
        "radius": float(data["radius"] * 1000),
    }


SET_ACTIONS = {
    "set_speed_limit": ("speed", _speed_parameters, {vol.Required("speed"): _speed}),
    "set_curfew": ("curfew", _curfew_parameters, {
        vol.Required("allowed_from"): cv.time, vol.Required("allowed_to"): cv.time}),
    "set_area_limit": ("area", _area_parameters, {
        vol.Required("zone"): cv.entity_domain("zone"),
        vol.Required("radius"): vol.All(vol.Coerce(float), vol.Range(min=1, max=650)),
        vol.Required("alert_when"): vol.In(["outside", "inside"])}),
}


def _find_vehicle(hass, device_id):
    """Return the car of the device, or the only car there is."""
    cars = [
        (account[DATA_COORDINATOR_FETCH], vehicle)
        for account in hass.data.get(DOMAIN, {}).values() if DATA_COORDINATOR_FETCH in account
        for vehicle in account[DATA_VEHICLES].values() if vehicle.restrictions_available
    ]
    if device_id:
        device = dr.async_get(hass).async_get(device_id)
        cars = [car for car in cars if device and (DOMAIN, car[1].vin) in device.identifiers]
    if not cars:
        raise ServiceValidationError("No car with speed, curfew and area limits was found")
    if len(cars) > 1:
        raise ServiceValidationError("There is more than one car: choose the device")
    return cars[0]


async def _run(hass, vehicle, coordinator, job):
    try:
        confirmed = await hass.async_add_executor_job(job)
    except NissanAuthError:
        raise
    except Exception as error:
        raise HomeAssistantError(f"The limit was not changed: {redact_vin(error, vehicle.vin)}") from error
    finally:
        coordinator.async_update_listeners()
    if not confirmed:
        raise HomeAssistantError("Nissan has not confirmed the change of the limit yet: check it in the app")


async def _set_limit(kind, get_parameters, call):
    hass, data = call.hass, call.data
    coordinator, vehicle = _find_vehicle(hass, data.get("device_id"))
    parameters = get_parameters(hass, data)

    def job():
        item = vehicle.set_restriction(
            kind, data["number"], parameters, REPEAT.get(data.get("repeat")), data["enabled"])
        return vehicle.wait_for_restriction(kind, data["number"], item)

    await _run(hass, vehicle, coordinator, job)


async def _remove_limit(call):
    coordinator, vehicle = _find_vehicle(call.hass, call.data.get("device_id"))
    kind, number = call.data["kind"], call.data["number"]

    def job():
        vehicle.delete_restriction(kind, number)
        return vehicle.wait_for_restriction(kind, number)

    await _run(call.hass, vehicle, coordinator, job)


def async_setup_services(hass):
    for name, (kind, get_parameters, fields) in SET_ACTIONS.items():
        hass.services.async_register(
            DOMAIN, name, partial(_set_limit, kind, get_parameters), vol.Schema({**SETTINGS, **fields}))
    hass.services.async_register(
        DOMAIN, "remove_limit", _remove_limit,
        vol.Schema({**COMMON, vol.Required("kind"): vol.In(["speed", "curfew", "area"])}))
