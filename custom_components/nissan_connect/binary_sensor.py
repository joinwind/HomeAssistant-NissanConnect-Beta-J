"""Support for Kamereon cars."""
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass

from .base import KamereonEntity, async_discover_entities
from .kamereon import ChargingStatus, Door, PluggedStatus, LockStatus, Feature
from .const import DOMAIN, DATA_VEHICLES, DATA_COORDINATOR_FETCH

async def async_setup_entry(hass, config, async_add_entities):
    """Set up the Kamereon sensors."""
    account_id = config.data['email']

    data = hass.data[DOMAIN][account_id][DATA_VEHICLES]
    coordinator = hass.data[DOMAIN][account_id][DATA_COORDINATOR_FETCH]

    async_discover_entities(config, coordinator, data, async_add_entities, _discover)


def _discover(vehicle, add):
    """Add the entities this vehicle has data for."""
    if Feature.BATTERY_STATUS in vehicle.features:
        add(ChargingStatusEntity)
        add(PluggedStatusEntity)
    if Feature.LOCK_STATUS_CHECK in vehicle.features:
        add(LockStatusEntity)
    if vehicle.hvac_status is not None:
        add(ClimateActiveEntity)
    for key in vehicle.windows or ():
        add(WindowEntity, key)
    for key in vehicle.door_locks or ():
        add(DoorLockEntity, key)
    if vehicle.tyre_warning is not None:
        add(TyreWarningEntity)
    if vehicle.warning_lamps is not None:
        add(WarningLampsEntity)
    if vehicle.engine_hood is not None:
        add(EngineHoodEntity)
    if vehicle.hazard_lamps in ('on', 'off'):
        add(HazardLampsEntity)
    for door, status in vehicle.door_status.items():
        if status is not None:
            add(DoorEntity, door)


class ChargingStatusEntity(KamereonEntity, BinarySensorEntity):
    """Representation of charging status."""
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING
    _attr_translation_key = "charging"

    @property
    def icon(self):
        """Return the icon."""
        return 'mdi:{}'.format('battery-charging' if self.is_on else 'battery-off')

    @property
    def is_on(self):
        """Return True if the binary sensor is on."""
        if self.vehicle.charging is None:
            return None
        return self.vehicle.charging is ChargingStatus.CHARGING

    @property
    def device_state_attributes(self):
        a = KamereonEntity.device_state_attributes.fget(self)
        a.update({
            'charging_speed': self.vehicle.charging_speed.value,
            'last_updated': self.vehicle.battery_status_last_updated,
        })
        return a


# The oil pressure switch reads 1 on a car with no lamp lit and the oil pressure
# warning off, so it looks like a switch state and is not counted as a warning
NOT_WARNINGS = ('oilPressureSwitch',)


class WarningLampsEntity(KamereonEntity, BinarySensorEntity):
    """On when a warning lamp of the instrument cluster is on."""
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "warning_lamps"
    _attr_icon = "mdi:car-light-alert"

    def _active(self):
        return sorted(k for k, v in (self.vehicle.warning_lamps or {}).items() if v and k not in NOT_WARNINGS)

    @property
    def is_on(self):
        if self.vehicle.warning_lamps is None:
            return None
        return bool(self._active())

    @property
    def extra_state_attributes(self):
        return {'active': self._active(), 'lamps': self.vehicle.warning_lamps}


class EngineHoodEntity(KamereonEntity, BinarySensorEntity):
    """On when the engine hood is open."""
    _attr_device_class = BinarySensorDeviceClass.DOOR
    _attr_translation_key = "engine_hood"

    @property
    def is_on(self):
        hood = self.vehicle.engine_hood
        return None if hood not in ('open', 'closed') else hood == 'open'


class HazardLampsEntity(KamereonEntity, BinarySensorEntity):
    """On while the hazard lamps are flashing."""
    _attr_device_class = BinarySensorDeviceClass.LIGHT
    _attr_translation_key = "hazard_lamps"

    @property
    def icon(self):
        """Return the icon."""
        return 'mdi:hazard-lights'

    @property
    def is_on(self):
        lamps = self.vehicle.hazard_lamps
        return None if lamps not in ('on', 'off') else lamps == 'on'


class DoorEntity(KamereonEntity, BinarySensorEntity):
    """On when the door or the hatch is open."""
    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(self, coordinator, vehicle, door):
        self._door = door
        self._attr_translation_key = 'hatch' if door is Door.HATCH else door.value + '_door'
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def icon(self):
        """Return the icon."""
        return 'mdi:car-back' if self._door is Door.HATCH else 'mdi:car-door'

    @property
    def is_on(self):
        status = self.vehicle.door_status[self._door]
        return None if status is None else status is LockStatus.OPEN


class PluggedStatusEntity(KamereonEntity, BinarySensorEntity):
    """Representation of plugged status."""
    _attr_device_class = BinarySensorDeviceClass.PLUG
    _attr_translation_key = "plugged"

    @property
    def icon(self):
        """Return the icon."""
        return 'mdi:{}'.format('power-plug' if self.is_on else 'power-plug-off')

    @property
    def is_on(self):
        """Return True if the binary sensor is on."""
        if self.vehicle.plugged_in is None:
            return None
        return self.vehicle.plugged_in is PluggedStatus.PLUGGED

    @property
    def device_state_attributes(self):
        a = KamereonEntity.device_state_attributes.fget(self)
        a.update({
            'plugged_in_time': self.vehicle.plugged_in_time,
            'unplugged_time': self.vehicle.unplugged_time,
            'last_updated': self.vehicle.battery_status_last_updated,
        })
        return a


class LockStatusEntity(KamereonEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.LOCK
    _attr_translation_key = "doors_locked"

    @property
    def icon(self):
        """Return the icon."""
        if self.vehicle.lock_status is None:
            return 'mdi:car-door'
        return 'mdi:car-door-lock' if self.vehicle.lock_status == LockStatus.LOCKED else 'mdi:car-door-lock-open'

    @property
    def is_on(self):
        # Without data the state is unknown. Reporting "off" would claim the
        # car is locked.
        if self.vehicle.lock_status is None:
            return None
        return self.vehicle.lock_status == LockStatus.UNLOCKED

class TyreWarningEntity(KamereonEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "tyre_warning"
    _attr_icon = "mdi:car-tire-alert"

    @property
    def is_on(self):
        return self.vehicle.tyre_warning


class WindowEntity(KamereonEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.WINDOW

    def __init__(self, coordinator, vehicle, key):
        self._key = key
        self._attr_translation_key = "window_" + key
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def is_on(self):
        status = (self.vehicle.windows or {}).get(self._key)
        return None if status is None else status == 'open'


class DoorLockEntity(KamereonEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.LOCK

    def __init__(self, coordinator, vehicle, key):
        self._key = key
        self._attr_translation_key = "door_lock_" + key
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def is_on(self):
        # Like the lock device class, on means unlocked
        status = (self.vehicle.door_locks or {}).get(self._key)
        return None if status is None else status == 'unlocked'


class ClimateActiveEntity(KamereonEntity, BinarySensorEntity):
    """On while the climate control is running."""
    _attr_translation_key = "climate_active"
    _attr_icon = "mdi:air-conditioner"

    @property
    def is_on(self):
        return self.vehicle.hvac_status
