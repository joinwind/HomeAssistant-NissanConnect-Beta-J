"""Remote lock and unlock on the cars that do not need the PIN of the app."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nissan_connect import lock as lock_platform
from custom_components.nissan_connect import async_update_listener
from custom_components.nissan_connect.config_flow import NissanConfigFlow
from custom_components.nissan_connect.const import (
    DATA_COORDINATOR_FETCH,
    DATA_VEHICLES,
    DOMAIN,
)
from custom_components.nissan_connect.kamereon import LockStatus, NCISession, kamereon

BFF = "https://nci-bff-web-prod.apps.eu2.kamereon.io/bff-web/"
CAR = "https://alliance-platform-caradapter-prod.apps.eu2.kamereon.io/car-adapter/"
STATUS = ("https://alliance-platform-action-status-polling-prod.apps.eu2.kamereon.io/"
          "v1/cars/TEST-VIN/actions/status")
USER = ("https://alliance-platform-usersadapter-prod.apps.eu2.kamereon.io/"
        "user-adapter/v1/users/current")
COMMAND = f"{CAR}v1/cars/TEST-VIN/actions/lock-unlock"
CCS2_CAR = {"ccsGen": "1", "services": (874, 878, 883, 886, 891)}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """A clock that moves only when the code sleeps."""
    clock = [0.0]
    monkeypatch.setattr(kamereon.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(kamereon.time, "sleep",
                        lambda s: clock.__setitem__(0, clock[0] + s))


def _car(requests_mock, **car):
    car = {**CCS2_CAR, **car}
    requests_mock.get(USER, json={"userId": "test-user"})
    requests_mock.get(f"{BFF}v5/users/test-user/cars", json={"data": [{
        **car, "vin": "test-vin", "modelName": "QASHQAI",
        "services": [{"id": s, "activationState": "ACTIVATED"} for s in car["services"]]}]})
    session = NCISession(region="EU")
    session._install_kamereon_token({
        "access_token": "token", "token_type": "Bearer", "expires_in": 1800})
    return session.fetch_vehicles()[0]


def _sent(requests_mock):
    return [r.json() for r in requests_mock.request_history if r.path.endswith("/lock-unlock")]


def _status(value, **more):
    return {"json": {"data": {"attributes": {"status": value, **more}}}}


def _lock_answer(requests_mock, status):
    requests_mock.get(f"{CAR}v1/cars/TEST-VIN/lock-status", json={"data": {"attributes": {
        "lockStatus": status, "lastUpdateTime": "2026-12-31T10:00:00Z"}}})


def _entity(hass, vehicle, **options):
    entry = MockConfigEntry(domain=DOMAIN, data={
        "email": "test@example.com", "remote_lock": True, **options})
    entity = lock_platform.DoorsLock(MagicMock(), vehicle, entry)
    entity.hass = hass
    entity.async_write_ha_state = MagicMock()
    return entity


@pytest.mark.parametrize("action", ["lock", "unlock"])
def test_the_command_has_only_the_fields_the_server_takes(requests_mock, action):
    """deviceId and duration gave a 400 on another Qashqai (dan-r #122)."""
    vehicle = _car(requests_mock)
    requests_mock.post(COMMAND, json={"data": {"id": "action-1"}})

    assert vehicle.lock_unlock(action) == "action-1"

    assert _sent(requests_mock) == [{"data": {"type": "LockUnlock", "attributes": {
        "action": action, "target": "doors_hatch"}}}]


@pytest.mark.parametrize("car", [
    {"ccsGen": "0"},
    {"ccsGen": "2"},
    {"ccsGen": None},
    {"services": (874, 886)},
    {"services": (874, 878)},
])
def test_other_cars_are_refused_without_sending_anything(requests_mock, car):
    vehicle = _car(requests_mock, **car)

    assert not vehicle.supports_remote_lock
    with pytest.raises(ValueError):
        vehicle.lock_unlock("lock")
    assert _sent(requests_mock) == []


def test_an_unknown_action_is_refused(requests_mock):
    vehicle = _car(requests_mock)
    with pytest.raises(ValueError):
        vehicle.lock_unlock("open")
    assert _sent(requests_mock) == []


def test_the_lock_service_is_not_reported_as_unknown(requests_mock):
    assert _car(requests_mock).unknown_service_ids == []


def test_waits_for_the_final_status(requests_mock):
    vehicle = _car(requests_mock)
    answers = requests_mock.get(STATUS, [
        {"status_code": 404, "json": {"errors": [{"code": "404"}]}},
        {"status_code": 502, "text": "<html>"},
        _status("PENDING"), _status("COMPLETED")])

    assert vehicle.wait_for_action("action-1") == ("COMPLETED", None)
    assert answers.call_count == 4
    assert answers.last_request.qs == {"actionid": ["action-1"]}


def test_no_final_status_is_not_a_success(requests_mock):
    vehicle = _car(requests_mock)
    requests_mock.get(STATUS, **_status("PENDING"))

    assert vehicle.wait_for_action("action-1") == (None, None)
    assert vehicle.wait_for_action(None) == (None, None)


async def test_there_is_no_lock_unless_asked_for():
    vehicle = MagicMock(supports_remote_lock=True)
    hass = MagicMock(data={DOMAIN: {"test@example.com": {
        DATA_VEHICLES: {"vin": vehicle}, DATA_COORDINATOR_FETCH: MagicMock()}}})
    added = []

    await lock_platform.async_setup_entry(
        hass, MagicMock(data={"email": "test@example.com"}), added.extend)
    assert added == []

    on = MagicMock(data={"email": "test@example.com", "remote_lock": True})
    await lock_platform.async_setup_entry(hass, on, added.extend)
    assert len(added) == 1

    vehicle.supports_remote_lock = False
    added.clear()
    await lock_platform.async_setup_entry(hass, on, added.extend)
    assert added == []


@pytest.mark.parametrize("status, expected", [
    (LockStatus.LOCKED, True), (LockStatus.UNLOCKED, False), (None, None)])
def test_the_state_is_the_one_nissan_reports(hass, status, expected):
    assert _entity(hass, MagicMock(lock_status=status)).is_locked is expected


async def test_locking_reads_the_state_back(hass, requests_mock):
    vehicle = _car(requests_mock)
    requests_mock.post(COMMAND, json={"data": {"id": "action-1"}})
    requests_mock.get(STATUS, **_status("COMPLETED"))
    _lock_answer(requests_mock, "locked")
    entity = _entity(hass, vehicle)

    await entity.async_lock()

    assert entity.is_locked is True
    assert not entity.is_locking
    entity.coordinator.async_update_listeners.assert_called_once_with()


async def test_a_refused_command_is_an_error(hass, requests_mock):
    vehicle = _car(requests_mock)
    requests_mock.post(COMMAND, json={"data": {"id": "action-1"}})
    requests_mock.get(STATUS, **_status("REJECTED", errorCode="12"))

    with pytest.raises(HomeAssistantError, match="REJECTED.*12"):
        await _entity(hass, vehicle).async_lock()


async def test_an_error_of_the_server_is_sent_once(hass, requests_mock):
    vehicle = _car(requests_mock)
    requests_mock.post(COMMAND, status_code=403, json={"errors": [{"code": "403", "detail": "test-vin"}]})
    entity = _entity(hass, vehicle)

    with pytest.raises(HomeAssistantError) as error:
        await entity.async_unlock()

    assert "test-vin" not in str(error.value).lower()
    assert len(_sent(requests_mock)) == 1
    assert not entity.is_unlocking


async def test_without_an_answer_the_state_decides(hass, requests_mock):
    vehicle = _car(requests_mock)
    requests_mock.post(COMMAND, json={"data": {}})
    entity = _entity(hass, vehicle)

    _lock_answer(requests_mock, "unlocked")
    with pytest.raises(HomeAssistantError, match="No confirmation"):
        await entity.async_lock()
    assert entity.is_locked is False

    _lock_answer(requests_mock, "locked")
    await entity.async_lock()
    assert entity.is_locked is True


async def test_the_code_is_only_for_unlocking(hass):
    vehicle = MagicMock(lock_status=LockStatus.LOCKED)
    entity = _entity(hass, vehicle, unlock_code="1234")
    entity._send = MagicMock()

    assert entity.code_format is not None
    for wrong in ({}, {"code": None}, {"code": "12345"}, {"code": "è"}):
        with pytest.raises(ServiceValidationError):
            await entity.async_unlock(**wrong)
    entity._send.assert_not_called()

    await entity.async_lock()
    await entity.async_unlock(code="1234")
    assert [c.args[0] for c in entity._send.call_args_list] == ["lock", "unlock"]


async def test_no_code_is_asked_when_none_is_set(hass):
    entity = _entity(hass, MagicMock(), unlock_code="")
    entity._send = MagicMock()
    assert entity.code_format is None
    await entity.async_unlock()
    entity._send.assert_called_once_with("unlock", LockStatus.UNLOCKED)


async def test_two_commands_do_not_overlap(hass):
    entity = _entity(hass, MagicMock())
    running = asyncio.Event()
    entity.hass = MagicMock()

    async def wait(*_):
        await running.wait()

    entity.hass.async_add_executor_job = wait
    first = asyncio.ensure_future(entity.async_lock())
    await asyncio.sleep(0)

    assert entity.is_locking
    with pytest.raises(HomeAssistantError, match="still running"):
        await entity.async_unlock()

    running.set()
    await first
    assert not entity.is_locking


async def test_changing_the_option_reloads_the_integration():
    hass = MagicMock(data={DOMAIN: {"test@example.com": {DATA_VEHICLES: {}, "remote_lock": False}}})
    hass.config_entries.async_reload = AsyncMock()
    entry = MagicMock(entry_id="entry", data={"email": "test@example.com", "remote_lock": True})

    await async_update_listener(hass, entry)

    hass.config_entries.async_reload.assert_awaited_once_with("entry")


async def test_an_empty_code_field_removes_the_code(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={
        "email": "test@example.com", "password": "x", "region": "EU",
        "remote_lock": True, "unlock_code": "1234"})
    entry.add_to_hass(hass)
    flow = NissanConfigFlow.async_get_options_flow(entry)
    flow.hass = hass

    form = await flow.async_step_init(None)
    assert {"remote_lock", "unlock_code"} <= {str(k) for k in form["data_schema"].schema}

    await flow.async_step_init({"remote_lock": True})
    assert entry.data["unlock_code"] == ""
