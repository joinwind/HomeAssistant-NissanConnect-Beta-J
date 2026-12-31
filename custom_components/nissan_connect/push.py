"""Receive the push messages that Nissan sends to its app.

Nissan sends a message when an alert comes and when a command ends. They only
tell this integration to read the new data now, not at the next update: their
content (VIN, user, position) is never stored nor logged.
"""
import asyncio
from collections import deque
import json
import logging
import re

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.requirements import RequirementsNotFound, async_process_requirements
from homeassistant.util import dt as dt_util

from .const import CONF_PUSH, DATA_COORDINATOR_FETCH, DATA_VEHICLES, DOMAIN
from .kamereon import NCISession, NissanAuthError

_LOGGER = logging.getLogger(__name__)

# The push project of the app MyNISSAN. These are not secrets: they are the same
# in every copy of the app, and only say which messages to listen to. To get the
# messages of a car, the login of its owner is needed.
PROJECT = {
    "project_id": "nissanconnecteurope",
    "app_id": "1:1083650654375:android:6e4e5bd9ae9a812f",
    "api_key": "AIzaSyAuipqOU_4N9IUjKlyFcatMQFpGUVCrTiQ",
    "messaging_sender_id": "1083650654375",
    "app_name": "nissan-connect-eu",
}
# Optional, in the configuration folder: used instead of the values above, in
# case Nissan changes them before a new version is out
PROJECT_FILE = "nissan_connect_push.json"

# Not in the manifest: it needs Home Assistant 2025.6, and on an earlier version
# the whole integration would not start. Installed when the option is on.
REQUIREMENTS = ["firebase-messaging>=0.4.5,<0.5"]

# Fired at each message
EVENT_PUSH = "nissan_connect_push"

# A command sends several messages in a few seconds: read the data once
REFRESH_DELAY = 3
# An alert may reach the phone before it is in the list of the notifications
ALERT_DELAYS = (1, 5, 15, 30)
CHECK_INTERVAL = 30
RETRY_FIRST = 30
RETRY_MAX = 3600

# The only values looked at, and only if they look like the name of a kind
KIND_FIELDS = ("actionType", "actionStatus", "notificationKey", "ruleKey", "key", "type", "category")
KIND = re.compile(r"[A-Za-z_.]{1,45}")


def load_project(path):
    """Return the push project: the one of the file if there is one, or the usual one."""
    try:
        with open(path, encoding="utf-8") as file:
            project = json.load(file)
    except FileNotFoundError:
        return PROJECT
    except (OSError, ValueError) as error:
        _LOGGER.warning("Could not read %s, not used: %s", PROJECT_FILE, type(error).__name__)
        return PROJECT
    if not isinstance(project, dict) or not all(
            isinstance(project.get(name), str) and project[name] for name in PROJECT):
        _LOGGER.warning("%s not used, it must have the fields %s", PROJECT_FILE, ", ".join(PROJECT))
        return PROJECT
    return project


def _store(hass, entry):
    return Store(hass, 1, f"{DOMAIN}.push.{entry.entry_id}", private=True)


def _create_client(http, project, credentials, on_message, on_credentials):
    # Imported here: only who turns the option on needs it
    from firebase_messaging import FcmPushClient, FcmRegisterConfig

    def pad(value):
        value = value.split(";")[0]
        return value + "=" * (-len(value) % 4)

    class Client(FcmPushClient):
        """The client, made to go on after a message it cannot read."""

        @staticmethod
        def _decrypt_raw_data(credentials, crypto_key_str, salt_str, raw_data):
            # Nissan's messages come without the padding the library expects
            return FcmPushClient._decrypt_raw_data(
                credentials, pad(crypto_key_str), pad(salt_str), raw_data)

        def _handle_data_message(self, msg):
            try:
                super()._handle_data_message(msg)
            except Exception as error:
                _LOGGER.debug("Push message not readable: %s", type(error).__name__)

    return Client(
        on_message,
        FcmRegisterConfig(
            project["project_id"], project["app_id"],
            project["api_key"], project["messaging_sender_id"]),
        credentials,
        on_credentials,
        http_client_session=http,
    )


def _is_stopped(client):
    return client.run_state.name in ("STOPPING", "STOPPED")


def _device_id(credentials):
    return credentials["fcm"]["installation"]["fid"]


class PushListener:
    """Keeps the connection open and refreshes the data at each message."""

    def __init__(self, hass, entry, session, project):
        self._hass = hass
        self._entry = entry
        self._session = session
        self._project = project
        self._store = _store(hass, entry)
        self._refresh = None
        self._alert = None
        self._client = None
        # Time, kind and names of the fields, for the diagnostics
        self.recent = deque(maxlen=20)

    @property
    def connected(self):
        return self._client is not None and self._client.is_started()

    @property
    def _data(self):
        return self._hass.data[DOMAIN][self._entry.data["email"]]

    async def run(self):
        """Stay connected until cancelled."""
        delay = RETRY_FIRST
        try:
            while True:
                try:
                    await self._listen()
                    delay = RETRY_FIRST
                except NissanAuthError:
                    _LOGGER.warning("Push messages: Nissan refused the login")
                except RequirementsNotFound:
                    _LOGGER.error(
                        "Push messages need the library %s, which could not be installed. "
                        "It needs Home Assistant 2025.6 or later", REQUIREMENTS[0])
                    return
                except Exception as error:
                    # The text of the error may hold the address or the user
                    level = logging.WARNING if delay == RETRY_FIRST else logging.DEBUG
                    _LOGGER.log(level, "Push messages not available, will retry: %s",
                                type(error).__name__)
                await asyncio.sleep(delay)
                delay = min(delay * 2, RETRY_MAX)
        finally:
            for task in (self._refresh, self._alert):
                if task:
                    task.cancel()

    async def _listen(self):
        """Register, then return when the connection is lost for good."""
        await async_process_requirements(self._hass, DOMAIN, REQUIREMENTS, False)
        saved = await self._store.async_load() or {}
        client = _create_client(
            async_get_clientsession(self._hass), self._project, saved.get("credentials"), self._on_message, None)
        try:
            token = await client.checkin_or_register()
            device_id = _device_id(client.credentials)
            # Saved before Nissan knows it, so that it can always be deleted
            await self._store.async_save({"credentials": client.credentials})
            old = saved.get("credentials")
            if old and _device_id(old) != device_id:
                await self._hass.async_add_executor_job(
                    self._session.unregister_push, _device_id(old))
            await self._hass.async_add_executor_job(
                self._session.register_push, token, device_id, self._project["app_name"])
            await client.start()
            self._client = client
            _LOGGER.debug("Listening to the push messages")
            while not _is_stopped(client):
                await asyncio.sleep(CHECK_INTERVAL)
        finally:
            if self._client:
                self._client = None
                await client.stop()

    def _on_message(self, message, persistent_id=None, context=None):
        data = message.get("data") if isinstance(message, dict) else None
        if not isinstance(data, dict):
            data = {}
        kinds = {
            name: data[name] for name in KIND_FIELDS
            if isinstance(data.get(name), str) and KIND.fullmatch(data[name])
        }
        self.recent.append({
            "time": dt_util.utcnow().isoformat(), "kinds": kinds, "fields": sorted(data)})
        _LOGGER.debug("Push message: %s", kinds)
        # For the automations: the same as in the diagnostics, never the content
        self._hass.bus.async_fire(EVENT_PUSH, {"kinds": kinds, "fields": sorted(data)})

        # The messages about a command have an action, the alerts do not
        if "actionType" not in data and (self._alert is None or self._alert.done()):
            self._alert = self._hass.async_create_task(self._read_alert())
        if self._refresh is None or self._refresh.done():
            self._refresh = self._hass.async_create_task(self._refresh_data())

    async def _refresh_data(self):
        await asyncio.sleep(REFRESH_DELAY)
        # A message that comes while the data is read needs another round
        self._refresh = None
        await self._data[DATA_COORDINATOR_FETCH].async_request_refresh()

    async def _read_alert(self):
        """Read the list of the notifications until the new one is there."""
        vehicles = list(self._data[DATA_VEHICLES].values())
        before = [vehicle.notifications for vehicle in vehicles]
        for delay in ALERT_DELAYS:
            await asyncio.sleep(delay)
            for vehicle in vehicles:
                try:
                    await self._hass.async_add_executor_job(vehicle.fetch_notifications_summary)
                except Exception as error:
                    _LOGGER.debug("Notifications not read: %s", type(error).__name__)
            if [vehicle.notifications for vehicle in vehicles] != before:
                self._data[DATA_COORDINATOR_FETCH].async_update_listeners()
                return


async def async_start(hass, entry, session):
    """Start to listen if the option is on, clean up if it was turned off."""
    if not entry.data.get(CONF_PUSH):
        await async_unregister(hass, entry, session)
        return None
    project = await hass.async_add_executor_job(load_project, hass.config.path(PROJECT_FILE))
    listener = PushListener(hass, entry, session, project)
    entry.async_create_background_task(hass, listener.run(), "nissan_connect push")
    return listener


async def async_unregister(hass, entry, session=None):
    """Tell Nissan to stop sending the messages here, and forget the keys."""
    store = _store(hass, entry)
    saved = await store.async_load()
    if not saved:
        return
    try:
        if session is None:
            session = NCISession(region=entry.data["region"])
            await hass.async_add_executor_job(
                session.login, entry.data["email"], entry.data["password"])
        await hass.async_add_executor_job(
            session.unregister_push, _device_id(saved["credentials"]))
    except Exception as error:
        # Kept: the next start tries again
        _LOGGER.warning("Could not delete the push registration at Nissan: %s",
                        type(error).__name__)
        return
    await store.async_remove()
