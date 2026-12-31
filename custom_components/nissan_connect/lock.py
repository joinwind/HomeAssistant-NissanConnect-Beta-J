"""Lock and unlock the doors, for the cars that do it without the app's PIN."""
import asyncio
import hmac
import logging
import time

from homeassistant.components.lock import LockEntity
from homeassistant.const import ATTR_CODE
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .base import KamereonEntity
from .const import CONF_REMOTE_LOCK, CONF_UNLOCK_CODE, DOMAIN, DATA_COORDINATOR_FETCH, DATA_VEHICLES
from .kamereon import LockStatus, NissanAuthError, redact_vin

_LOGGER = logging.getLogger(__name__)

# After the command is done, the new state takes a few seconds to arrive
STATUS_ATTEMPTS = 5
STATUS_INTERVAL = 3


async def async_setup_entry(hass, entry, async_add_entities):
    # Off unless the owner asks for it: whoever controls Home Assistant could
    # open the car
    if not entry.data.get(CONF_REMOTE_LOCK):
        return

    data = hass.data[DOMAIN][entry.data['email']]
    async_add_entities([
        DoorsLock(data[DATA_COORDINATOR_FETCH], vehicle, entry)
        for vehicle in data[DATA_VEHICLES].values()
        if vehicle.supports_remote_lock
    ])


class DoorsLock(KamereonEntity, LockEntity):
    _attr_translation_key = "doors"

    def __init__(self, coordinator, vehicle, entry):
        KamereonEntity.__init__(self, coordinator, vehicle)
        self._entry = entry
        self._busy = asyncio.Lock()

    @property
    def icon(self):
        return None

    @property
    def is_locked(self):
        # Without data the state is unknown, never "locked"
        if self.vehicle.lock_status is None:
            return None
        return self.vehicle.lock_status == LockStatus.LOCKED

    @property
    def code_format(self):
        # Home Assistant asks for a code on both commands. Locking takes any,
        # also none.
        return ".*" if self._entry.data.get(CONF_UNLOCK_CODE) else None

    async def async_lock(self, **kwargs):
        await self._command('lock', LockStatus.LOCKED)

    async def async_unlock(self, **kwargs):
        code = self._entry.data.get(CONF_UNLOCK_CODE)
        if code and not hmac.compare_digest(
                str(kwargs.get(ATTR_CODE) or "").encode(), code.encode()):
            raise ServiceValidationError("Wrong code: the car was not unlocked")
        await self._command('unlock', LockStatus.UNLOCKED)

    async def _command(self, action, expected):
        if self._busy.locked():
            raise HomeAssistantError("A command to the doors is still running")
        async with self._busy:
            self._attr_is_locking = action == 'lock'
            self._attr_is_unlocking = action == 'unlock'
            self.async_write_ha_state()
            try:
                await self.hass.async_add_executor_job(self._send, action, expected)
            finally:
                self._attr_is_locking = self._attr_is_unlocking = False
                self.coordinator.async_update_listeners()

    def _send(self, action, expected):
        try:
            action_id = self.vehicle.lock_unlock(action)
            status, error_code = self.vehicle.wait_for_action(action_id)
        except NissanAuthError:
            raise
        except Exception as error:
            raise HomeAssistantError(
                f"The {action} command failed: {redact_vin(error, self.vehicle.vin)}") from error
        if status is not None and status != 'COMPLETED':
            raise HomeAssistantError(
                f"The car did not {action}: {status}" + (f" (code {error_code})" if error_code else ""))

        reached = self._read_status(expected)
        if status is None and not reached:
            raise HomeAssistantError(
                f"No confirmation of the {action} command: check the car")

    def _read_status(self, expected):
        """Read the real state from Nissan, it is never assumed."""
        for _ in range(STATUS_ATTEMPTS):
            time.sleep(STATUS_INTERVAL)
            try:
                self.vehicle.fetch_lock_status()
            except NissanAuthError:
                raise
            except Exception as error:
                _LOGGER.debug("No lock status: %s", redact_vin(error, self.vehicle.vin))
                continue
            if self.vehicle.lock_status == expected:
                return True
        return False
