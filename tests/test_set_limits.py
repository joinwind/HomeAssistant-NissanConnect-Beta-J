"""Setting and removing the limits of the app from Home Assistant."""
import asyncio
from pathlib import Path
from time import sleep as real_sleep
from unittest.mock import MagicMock

import pytest
import voluptuous as vol
import yaml
from freezegun import freeze_time
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nissan_connect.const import DATA_COORDINATOR_FETCH, DATA_VEHICLES, DOMAIN
from custom_components.nissan_connect.kamereon import NCISession, kamereon
from custom_components.nissan_connect.services import async_setup_services

BFF = "https://nci-bff-web-prod.apps.eu2.kamereon.io/bff-web/"
SETTINGS = f"{BFF}v1/cars/TEST-VIN/settings/"
USER = ("https://alliance-platform-usersadapter-prod.apps.eu2.kamereon.io/"
        "user-adapter/v1/users/current")


class Nissan:
    """Keeps the limits like the server, and records what is sent."""

    KEYS = {"speed": "speedRestrictions", "curfew": "curfewRestrictions", "area": "areaRestrictions"}

    def __init__(self, mock):
        self.limits = {key: [] for key in self.KEYS.values()}
        self.sent = []
        self.keeps = True
        mock.get(f"{SETTINGS}gfc_restrictions", json=lambda *_: self.limits)
        for kind, key in self.KEYS.items():
            mock.post(f"{SETTINGS}{kind}_restrictions", json=self._post(key))
            for number in (1, 2, 3):
                mock.delete(f"{SETTINGS}{kind}_restrictions/{number}", json=self._delete(key, number))

    def _post(self, key):
        def post(request, context):
            body = request.json()
            assert list(body) == [key]
            item, = body[key]
            self.sent.append(item)
            if self.keeps:
                self.limits[key] = [i for i in self.limits[key] if i["id"] != item["id"]] + [item]
            return body
        return post

    def _delete(self, key, number):
        def delete(request, context):
            self.sent.append(("DELETE", key, number))
            if self.keeps:
                self.limits[key] = [i for i in self.limits[key] if i["id"] != number]
            return {}
        return delete


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(kamereon.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(kamereon.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))


def _vehicle(requests_mock, service="894"):
    requests_mock.get(USER, json={"userId": "test-user"})
    requests_mock.get(f"{BFF}v5/users/test-user/cars", json={"data": [{
        "vin": "test-vin", "modelName": "QASHQAI",
        "services": [{"id": service, "activationState": "ACTIVATED"}]}]})
    session = NCISession(region="EU")
    session._install_kamereon_token({
        "access_token": "token", "token_type": "Bearer", "expires_in": 1800})
    return session.fetch_vehicles()[0]


@pytest.fixture
async def nissan(hass, requests_mock):
    await hass.config.async_set_time_zone("Europe/Rome")
    server = Nissan(requests_mock)
    server.vehicle = _vehicle(requests_mock)
    server.coordinator = MagicMock()
    hass.data[DOMAIN] = {"test@example.com": {
        DATA_VEHICLES: {"test-vin": server.vehicle}, DATA_COORDINATOR_FETCH: server.coordinator}}
    async_setup_services(hass)
    return server


async def _call(hass, action, **data):
    await hass.services.async_call(DOMAIN, action, data, blocking=True)


@freeze_time("2026-12-31 12:00:00")
async def test_a_new_speed_limit(hass, nissan):
    await _call(hass, "set_speed_limit", speed=130)

    assert nissan.sent == [{
        "id": 1, "name": "Home Assistant", "emoji": "U+1F697", "popup": "on", "enable": True,
        "cyclic": "oneTimePerTrip", "startDate": "2026-12-31T12:00:00Z",
        "endDate": "2036-12-28T12:00:00Z", "parameters": {"speedLimit": 130}}]
    assert nissan.vehicle.restrictions["speedRestrictions"] == nissan.sent
    nissan.coordinator.async_update_listeners.assert_called_once_with()


async def test_an_existing_limit_keeps_what_is_not_changed(hass, nissan):
    nissan.limits["speedRestrictions"] = [
        {"id": 1, "name": "one", "parameters": {"speedLimit": 50}},
        {"id": 2, "name": "Motorway", "emoji": None, "popup": "off", "enable": True, "cyclic": "day",
         "startDate": "2026-01-01T00:00:00Z", "endDate": "2030-01-01T00:00:00Z",
         "parameters": {"speedLimit": 130}}]

    await _call(hass, "set_speed_limit", speed=110, number=2, enabled=False)

    assert nissan.sent == [{
        "id": 2, "name": "Motorway", "emoji": "U+1F697", "popup": "off", "enable": False, "cyclic": "day",
        "startDate": "2026-01-01T00:00:00Z", "endDate": "2030-01-01T00:00:00Z",
        "parameters": {"speedLimit": 110}}]
    assert nissan.limits["speedRestrictions"][0]["parameters"] == {"speedLimit": 50}


@freeze_time("2026-12-31 12:00:00")
async def test_the_curfew_is_sent_in_utc_and_without_dates(hass, nissan):
    await _call(hass, "set_curfew", allowed_from="06:30", allowed_to="23:00:00", repeat="every_day")

    item, = nissan.sent
    assert item["parameters"] == {"beginTime": "05:30Z", "endTime": "22:00Z"}
    assert item["cyclic"] == "day"
    assert "startDate" not in item and "endDate" not in item


@freeze_time("2026-07-01 12:00:00")
async def test_the_curfew_follows_summer_time(hass, nissan):
    await _call(hass, "set_curfew", allowed_from="06:30", allowed_to="23:00")
    assert nissan.sent[0]["parameters"] == {"beginTime": "04:30Z", "endTime": "21:00Z"}


@pytest.mark.parametrize("alert_when, inclusive", [("outside", True), ("inside", False)])
async def test_an_area_around_a_zone(hass, nissan, alert_when, inclusive):
    hass.states.async_set("zone.test", "0", {
        "latitude": 1.5, "longitude": -2.5, "friendly_name": "Test"})

    await _call(hass, "set_area_limit", zone="zone.test", radius=5, alert_when=alert_when)

    assert nissan.sent[0]["parameters"] == {
        "type": "circle", "inclusive": inclusive, "firstLatitude": 1.5, "firstLongitude": -2.5,
        "firstAddress": "Test", "radius": 5000.0}


async def test_fields_the_app_does_not_send_are_left_out(hass, nissan):
    """Nissan did not keep an area sent with the modes of its position."""
    hass.states.async_set("zone.test", "0", {
        "latitude": 1.5, "longitude": 2.5, "friendly_name": "Test"})
    nissan.limits["areaRestrictions"] = [{
        "id": 1, "name": "Old", "status": "x",
        "parameters": {"radius": 1000.0, "firstLatitudeMode": "north", "secondCountry": ""}}]

    await _call(hass, "set_area_limit", zone="zone.test", radius=5, alert_when="outside")

    assert set(nissan.sent[0]) == {"id", "name", "emoji", "popup", "enable", "cyclic",
                                   "startDate", "endDate", "parameters"}
    assert nissan.sent[0]["name"] == "Old"
    assert set(nissan.sent[0]["parameters"]) == {
        "type", "inclusive", "firstLatitude", "firstLongitude", "firstAddress", "radius"}


async def test_two_changes_wait_for_each_other(hass, nissan, monkeypatch):
    """The second one must go out after Nissan has confirmed the first."""
    events = []
    monkeypatch.setattr(nissan.vehicle, "set_restriction",
                        lambda kind, *_: events.append(f"send {kind}"))

    def confirm(kind, *_):
        real_sleep(0.05)
        events.append(f"confirmed {kind}")
        return True

    monkeypatch.setattr(nissan.vehicle, "wait_for_restriction", confirm)
    await asyncio.gather(
        _call(hass, "set_speed_limit", speed=100),
        _call(hass, "set_curfew", allowed_from="06:00", allowed_to="23:00"))

    assert events in (
        ["send speed", "confirmed speed", "send curfew", "confirmed curfew"],
        ["send curfew", "confirmed curfew", "send speed", "confirmed speed"])


async def test_an_unknown_zone_sends_nothing(hass, nissan):
    with pytest.raises(ServiceValidationError):
        await _call(hass, "set_area_limit", zone="zone.nowhere", radius=5, alert_when="inside")
    assert nissan.sent == []


async def test_only_the_chosen_limit_is_removed(hass, nissan):
    nissan.limits["speedRestrictions"] = [{"id": 1}, {"id": 2}]

    await _call(hass, "remove_limit", kind="speed", number=2)

    assert nissan.sent == [("DELETE", "speedRestrictions", 2)]
    assert nissan.vehicle.restrictions["speedRestrictions"] == [{"id": 1}]


@pytest.mark.parametrize("action, data", [
    ("set_speed_limit", {"speed": 100}),
    ("remove_limit", {"kind": "speed"}),
])
async def test_a_change_that_nissan_does_not_show_is_an_error(hass, nissan, action, data):
    nissan.keeps = False
    nissan.limits["speedRestrictions"] = [{"id": 1, "enable": True, "parameters": {"speedLimit": 50}}]
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await _call(hass, action, **data)
    assert len(nissan.sent) == 1


@pytest.mark.parametrize("answer", [
    {"status_code": 403, "json": {"errors": [{"code": "403", "detail": "test-vin"}]}},
    {"status_code": 500, "text": "<html>"},
])
async def test_a_refusal_is_reported_and_not_sent_again(hass, nissan, requests_mock, answer):
    refused = requests_mock.post(f"{SETTINGS}speed_restrictions", **answer)
    with pytest.raises(HomeAssistantError) as error:
        await _call(hass, "set_speed_limit", speed=100)
    assert "test-vin" not in str(error.value).lower()
    assert refused.call_count == 1


async def test_an_empty_answer_is_accepted(hass, nissan, requests_mock):
    requests_mock.delete(f"{SETTINGS}speed_restrictions/1", status_code=204)
    await _call(hass, "remove_limit", kind="speed")


async def test_nothing_is_sent_when_the_current_limits_cannot_be_read(hass, nissan, requests_mock):
    requests_mock.get(f"{SETTINGS}gfc_restrictions", json={"errors": [{"code": "500"}]})
    with pytest.raises(HomeAssistantError):
        await _call(hass, "set_speed_limit", speed=100)
    assert nissan.sent == []


@pytest.mark.parametrize("action, data", [
    ("set_speed_limit", {"speed": 0}),
    ("set_speed_limit", {"speed": 205}),
    ("set_speed_limit", {"speed": 52}),
    ("set_speed_limit", {"speed": 50, "number": 4}),
    ("set_speed_limit", {"speed": 50, "repeat": "yearly"}),
    ("set_area_limit", {"zone": "zone.home", "radius": 0.1, "alert_when": "inside"}),
    ("set_area_limit", {"zone": "light.lamp", "radius": 1, "alert_when": "inside"}),
    ("remove_limit", {"kind": "all"}),
])
async def test_wrong_values_are_refused(hass, nissan, action, data):
    with pytest.raises(vol.Invalid):
        await _call(hass, action, **data)
    assert nissan.sent == []


async def test_the_same_two_times_and_a_second_curfew_are_refused(hass, nissan):
    with pytest.raises(ServiceValidationError):
        await _call(hass, "set_curfew", allowed_from="06:30", allowed_to="06:30")
    with pytest.raises(HomeAssistantError):
        await _call(hass, "set_curfew", allowed_from="06:30", allowed_to="07:30", number=2)
    assert nissan.sent == []


async def test_the_car_is_chosen_by_its_device(hass, nissan, requests_mock):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, nissan.vehicle.vin)})
    other = MagicMock(vin="other", restrictions_available=True)
    hass.data[DOMAIN]["test@example.com"][DATA_VEHICLES]["other"] = other

    with pytest.raises(ServiceValidationError, match="more than one"):
        await _call(hass, "set_speed_limit", speed=50)
    with pytest.raises(ServiceValidationError, match="No car"):
        await _call(hass, "set_speed_limit", speed=50, device_id="unknown")
    await _call(hass, "set_speed_limit", speed=50, device_id=device.id)

    assert len(nissan.sent) == 1
    other.set_restriction.assert_not_called()


async def test_a_car_without_the_services_is_refused(hass, nissan, requests_mock):
    hass.data[DOMAIN]["test@example.com"][DATA_VEHICLES] = {
        "test-vin": _vehicle(requests_mock, service="1")}
    with pytest.raises(ServiceValidationError):
        await _call(hass, "set_speed_limit", speed=50)


async def test_every_field_is_described(hass, nissan):
    folder = Path(kamereon.__file__).parents[1]
    described = yaml.safe_load((folder / "services.yaml").read_text())
    registered = hass.services.async_services()[DOMAIN]
    assert set(described) == set(registered)
    for language in ("en", "it"):
        texts = yaml.safe_load((folder / "translations" / f"{language}.json").read_text())["services"]
        for name, action in described.items():
            assert set(action["fields"]) == set(texts[name]["fields"])
            assert set(action["fields"]) <= {str(k) for k in registered[name].schema.schema}
