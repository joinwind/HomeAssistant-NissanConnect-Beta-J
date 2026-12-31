"""The push messages of Nissan: registration, messages and clean-up."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.requirements import RequirementsNotFound
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.nissan_connect import async_remove_entry, async_update_listener, push
from custom_components.nissan_connect.config_flow import NissanConfigFlow
from custom_components.nissan_connect.const import (
    DATA_COORDINATOR_FETCH,
    DATA_PUSH,
    DATA_VEHICLES,
    DOMAIN,
)
from custom_components.nissan_connect.diagnostics import async_get_config_entry_diagnostics
from custom_components.nissan_connect.kamereon import NCISession

PROJECT = {"project_id": "p", "app_id": "a", "api_key": "k",
           "messaging_sender_id": "1", "app_name": "test-app"}
USER = ("https://alliance-platform-usersadapter-prod.apps.eu2.kamereon.io/"
        "user-adapter/v1/users/current")
TOKENS = ("https://alliance-platform-notifications-prod.apps.eu2.kamereon.io/"
          "notifications/v1/fcm-token/users/test-user")
COMMAND = {"data": {"actionType": "HORN_LIGHTS", "vin": "SECRET-VIN", "userId": "SECRET"}}
real_sleep = asyncio.sleep


def _credentials(device="device-1"):
    return {"fcm": {"installation": {"fid": device}, "registration": {"token": "token"}}}


class FakeClient:
    """Stands for the client of the library."""

    def __init__(self, device="device-1", fail=None):
        self.credentials = _credentials(device)
        self.fail = fail
        self.run_state = SimpleNamespace(name="CREATED")
        self.stopped = False

    async def checkin_or_register(self):
        if self.fail:
            raise self.fail
        return "token"

    async def start(self):
        self.run_state = SimpleNamespace(name="STARTED")

    async def stop(self):
        self.stopped = True
        self.run_state = SimpleNamespace(name="STOPPED")

    def is_started(self):
        return self.run_state.name == "STARTED"


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test@example.com", data={
        "email": "test@example.com", "password": "pw", "region": "EU", "push": True})
    entry.add_to_hass(hass)
    coordinator = MagicMock(async_request_refresh=AsyncMock(), async_refresh=AsyncMock())
    hass.data[DOMAIN] = {"test@example.com": {
        DATA_VEHICLES: {}, DATA_COORDINATOR_FETCH: coordinator, "push": True}}
    return entry


@pytest.fixture
def listener(hass, entry, monkeypatch):
    monkeypatch.setattr(push.asyncio, "sleep", lambda _: real_sleep(0))
    monkeypatch.setattr(push, "async_process_requirements", AsyncMock())
    return push.PushListener(hass, entry, MagicMock(), PROJECT)


def _session(requests_mock):
    requests_mock.get(USER, json={"userId": "test-user"})
    session = NCISession(region="EU")
    session._install_kamereon_token({
        "access_token": "token", "token_type": "Bearer", "expires_in": 1800})
    return session


def test_registration_sends_what_the_app_sends(requests_mock):
    sent = requests_mock.put(TOKENS, status_code=201)
    _session(requests_mock).register_push("fcm", "device-1", "test-app")
    assert sent.last_request.json() == {
        "deviceType": "android", "projectName": "test-app",
        "fcmToken": "fcm", "deviceId": "device-1"}


@pytest.mark.parametrize("status", [200, 404])
def test_only_this_device_is_deleted(requests_mock, status):
    sent = requests_mock.delete(f"{TOKENS}/device/device-1", status_code=status)
    _session(requests_mock).unregister_push("device-1")
    assert sent.called_once


def test_a_refused_registration_does_not_show_the_token(requests_mock):
    requests_mock.put(TOKENS, status_code=500, text="SECRET")
    with pytest.raises(RuntimeError) as error:
        _session(requests_mock).register_push("SECRET", "device-1", "test-app")
    assert "SECRET" not in str(error.value)


@pytest.mark.parametrize("content, used", [
    (json.dumps(PROJECT), True), ("not json", False), ("[]", False),
    (json.dumps({**PROJECT, "api_key": ""}), False), (None, False)])
def test_a_valid_file_is_used_instead_of_the_usual_project(tmp_path, content, used):
    path = tmp_path / "push.json"
    if content is not None:
        path.write_text(content)
    assert push.load_project(path) == (PROJECT if used else push.PROJECT)


def test_the_usual_project_is_complete():
    assert set(push.PROJECT) == set(PROJECT) and all(push.PROJECT.values())


async def _run(listener, monkeypatch, client):
    monkeypatch.setattr(push, "_create_client", lambda *_: client)
    task = asyncio.create_task(listener.run())
    for _ in range(200):
        await real_sleep(0.001)
        if listener.connected:
            break
    return task


async def test_connects_registers_and_stops(hass, entry, listener, monkeypatch):
    client = FakeClient()
    task = await _run(listener, monkeypatch, client)
    assert listener.connected
    listener._session.register_push.assert_called_once_with("token", "device-1", "test-app")
    assert (await push._store(hass, entry).async_load())["credentials"] == _credentials()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client.stopped and not listener.connected


async def test_a_new_identity_replaces_the_old_one(hass, entry, listener, monkeypatch):
    await push._store(hass, entry).async_save({"credentials": _credentials("old")})
    task = await _run(listener, monkeypatch, FakeClient("new"))
    task.cancel()
    listener._session.unregister_push.assert_called_once_with("old")


async def test_keeps_trying_without_showing_the_error(listener, monkeypatch, caplog):
    clients = [FakeClient(fail=RuntimeError("SECRET")), FakeClient()]
    monkeypatch.setattr(push, "_create_client", lambda *_: clients.pop(0))
    task = asyncio.create_task(listener.run())
    for _ in range(200):
        await real_sleep(0.001)
        if listener.connected:
            break
    task.cancel()
    assert listener.connected or not clients
    assert "will retry: RuntimeError" in caplog.text
    assert "SECRET" not in caplog.text


async def test_the_library_is_installed_only_when_needed(listener, monkeypatch):
    assert not push.async_process_requirements.called
    task = await _run(listener, monkeypatch, FakeClient())
    task.cancel()
    assert push.async_process_requirements.await_args.args[1:] == (DOMAIN, push.REQUIREMENTS, False)


async def test_without_the_library_it_stops_and_says_why(listener, monkeypatch, caplog):
    push.async_process_requirements.side_effect = RequirementsNotFound(DOMAIN, push.REQUIREMENTS)
    await asyncio.wait_for(listener.run(), 2)
    assert "2025.6" in caplog.text and not listener.connected


def test_the_library_is_not_in_the_manifest():
    # On Home Assistant before 2025.6 it would stop the whole integration
    manifest = json.loads(Path(push.__file__).with_name("manifest.json").read_text())
    assert not [r for r in manifest["requirements"] if "firebase" in r]


def test_requirements_txt_has_the_same_version():
    lines = Path(__file__).parents[1].joinpath("requirements.txt").read_text().splitlines()
    assert set(push.REQUIREMENTS) <= set(lines)


async def test_connects_again_when_the_library_gives_up(listener, monkeypatch):
    first, second = FakeClient(), FakeClient()
    clients = [first, second]
    monkeypatch.setattr(push, "_create_client", lambda *_: clients.pop(0))
    task = asyncio.create_task(listener.run())
    for _ in range(100):
        await real_sleep(0.001)
    first.run_state = SimpleNamespace(name="STOPPED")
    for _ in range(100):
        await real_sleep(0.001)
    task.cancel()
    assert not clients and second.is_started()


async def test_a_burst_of_messages_reads_the_data_once(hass, entry, listener, caplog):
    caplog.set_level("DEBUG")
    for _ in range(4):
        listener._on_message(COMMAND)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN]["test@example.com"][DATA_COORDINATOR_FETCH]
    coordinator.async_request_refresh.assert_awaited_once()

    listener._on_message(COMMAND)
    await hass.async_block_till_done()
    assert coordinator.async_request_refresh.await_count == 2
    assert "SECRET" not in caplog.text


async def test_an_alert_is_read_until_it_is_listed(hass, listener):
    vehicle = MagicMock(notifications=[])
    answers = [[], [], [{"key": "speed.infringement"}]]
    vehicle.fetch_notifications_summary.side_effect = (
        lambda: setattr(vehicle, "notifications", answers.pop(0)))
    listener._data[DATA_VEHICLES]["VIN"] = vehicle

    listener._on_message({"data": {"ruleKey": "speed.infringement"}})
    await hass.async_block_till_done()

    assert vehicle.fetch_notifications_summary.call_count == 3
    listener._data[DATA_COORDINATOR_FETCH].async_update_listeners.assert_called_once()


@pytest.mark.parametrize("message", [None, {}, {"data": None}, {"data": "x"}, {"message": b"x"}])
async def test_strange_messages_do_no_harm(hass, listener, message):
    listener._on_message(message)
    await hass.async_block_till_done()


async def test_diagnostics_have_no_content(hass, entry, listener):
    listener._on_message(COMMAND)
    listener._on_message({"data": {"key": "Via Roma 1, Milano", "title": "SECRET"}})
    listener._data[DATA_PUSH] = listener
    text = json.dumps((await async_get_config_entry_diagnostics(hass, entry))["push"])
    await hass.async_block_till_done()
    assert "HORN_LIGHTS" in text and "title" in text
    assert "SECRET" not in text and "Roma" not in text


async def test_turning_it_off_deletes_the_registration(hass, entry):
    await push._store(hass, entry).async_save({"credentials": _credentials()})
    hass.config_entries.async_update_entry(entry, data={**entry.data, "push": False})
    session = MagicMock()
    assert await push.async_start(hass, entry, session) is None
    session.unregister_push.assert_called_once_with("device-1")
    assert await push._store(hass, entry).async_load() is None


async def test_a_failed_deletion_is_tried_again_later(hass, entry, caplog):
    await push._store(hass, entry).async_save({"credentials": _credentials()})
    session = MagicMock()
    session.unregister_push.side_effect = RuntimeError("SECRET")
    await push.async_unregister(hass, entry, session)
    assert await push._store(hass, entry).async_load()
    assert "SECRET" not in caplog.text


async def test_deleting_the_integration_deletes_the_registration(hass, entry, monkeypatch):
    await push._store(hass, entry).async_save({"credentials": _credentials()})
    session = MagicMock()
    monkeypatch.setattr(push, "NCISession", lambda **_: session)
    await async_remove_entry(hass, entry)
    session.login.assert_called_once()
    session.unregister_push.assert_called_once_with("device-1")


async def test_off_by_default_does_nothing(hass, entry):
    hass.config_entries.async_update_entry(entry, data={
        k: v for k, v in entry.data.items() if k != "push"})
    session = MagicMock()
    assert await push.async_start(hass, entry, session) is None
    assert not session.mock_calls


async def test_changing_the_option_reloads(hass, entry, monkeypatch):
    reload = AsyncMock()
    monkeypatch.setattr(hass.config_entries, "async_reload", reload)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "push": False})
    await async_update_listener(hass, entry)
    reload.assert_awaited_once()


@pytest.mark.parametrize("data, default", [({}, False), ({"push": True}, True)])
async def test_option_is_always_offered_and_off_by_default(hass, data, default):
    flow = NissanConfigFlow.async_get_options_flow(MockConfigEntry(domain=DOMAIN, data=data))
    flow.hass = hass
    form = await flow.async_step_init(None)
    key = next(k for k in form["data_schema"].schema if k == "push")
    assert key.default() is default


def test_the_real_client_accepts_messages_without_padding(monkeypatch):
    from firebase_messaging import FcmPushClient
    seen = []
    monkeypatch.setattr(FcmPushClient, "_decrypt_raw_data",
                        staticmethod(lambda *args: seen.append(args[1:3])))
    client = push._create_client(None, PROJECT, None, lambda *_: None, None)
    client._decrypt_raw_data({}, "abcde;x=1", "abcdefg", b"")
    assert seen == [("abcde===", "abcdefg=")]


def test_the_real_client_survives_a_message_it_cannot_read(monkeypatch):
    from firebase_messaging import FcmPushClient
    monkeypatch.setattr(FcmPushClient, "_handle_data_message", MagicMock(side_effect=ValueError))
    client = push._create_client(None, PROJECT, None, lambda *_: None, None)
    client._handle_data_message(None)


async def test_each_message_fires_an_event_without_its_content(hass, listener):
    events = async_capture_events(hass, "nissan_connect_push")

    listener._on_message({"data": {"ruleKey": "speed.infringement", "title": "SECRET"}})
    listener._on_message({"data": {"key": "Via Roma 1, Milano"}})
    listener._on_message(None)
    await hass.async_block_till_done()

    assert [event.data for event in events] == [
        {"kinds": {"ruleKey": "speed.infringement"}, "fields": ["ruleKey", "title"]},
        {"kinds": {}, "fields": ["key"]},
        {"kinds": {}, "fields": []}]


async def test_the_event_has_the_result_of_a_command(hass, listener):
    events = async_capture_events(hass, "nissan_connect_push")

    listener._on_message({"data": {
        "actionType": "HORN_LIGHTS", "actionStatus": "COMPLETED", "vin": "SECRET", "error": "SECRET"}})
    await hass.async_block_till_done()

    assert events[0].data["kinds"] == {"actionType": "HORN_LIGHTS", "actionStatus": "COMPLETED"}
