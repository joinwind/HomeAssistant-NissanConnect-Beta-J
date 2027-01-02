import logging
import math
from datetime import datetime, timezone

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.restore_state import RestoredExtraData, RestoreEntity
from homeassistant.const import PERCENTAGE, UnitOfLength, UnitOfPressure, UnitOfSpeed, UnitOfTemperature, UnitOfTime, UnitOfVolume
from homeassistant.components.sensor import SensorStateClass
from .base import KamereonEntity, async_discover_entities
from .kamereon import ChargingSpeed, Feature
from .const import DOMAIN, DATA_VEHICLES, DATA_COORDINATOR_FETCH, DATA_COORDINATOR_STATISTICS
_LOGGER = logging.getLogger(__name__)

# Home Assistant before 2025.3 does not have it: there the unit is only a text
ENERGY_DISTANCE = getattr(SensorDeviceClass, "ENERGY_DISTANCE", None)


async def async_setup_entry(hass, config, async_add_entities):
    """Set up the Kamereon sensors."""
    account_id = config.data['email']

    data = hass.data[DOMAIN][account_id][DATA_VEHICLES]
    coordinator = hass.data[DOMAIN][account_id][DATA_COORDINATOR_FETCH]
    coordinator_stats = hass.data[DOMAIN][account_id][DATA_COORDINATOR_STATISTICS]

    entities = []

    imperial_distance = config.data.get("imperial_distance", False)

    for vehicle in data:
        entities.append(TimestampSensor(coordinator, data[vehicle], 'last_updated', 'last_updated', 'mdi:clock-time-eleven-outline'))
        if Feature.DRIVING_JOURNEY_HISTORY in data[vehicle].features:
            entities += [
                StatisticSensor(coordinator_stats, data[vehicle], 'daily', lambda x: x.total_distance, 'daily_distance', 'mdi:map-marker-distance', SensorDeviceClass.DISTANCE, UnitOfLength.KILOMETERS, 0, imperial_distance),
                TripCountSensor(coordinator_stats, data[vehicle], 'daily', lambda x: x.trip_count, 'daily_trips', 'mdi:hiking', None, None, 0),
                StatisticSensor(coordinator_stats, data[vehicle], 'monthly', lambda x: x.total_distance, 'monthly_distance', 'mdi:map-marker-distance', SensorDeviceClass.DISTANCE, UnitOfLength.KILOMETERS, 0, imperial_distance),
                TripCountSensor(coordinator_stats, data[vehicle], 'monthly', lambda x: x.trip_count, 'monthly_trips', 'mdi:hiking',  None, None, 0),
                StatisticSensor(coordinator_stats, data[vehicle], 'yearly', lambda x: x.total_distance, 'yearly_distance', 'mdi:map-marker-distance', SensorDeviceClass.DISTANCE, UnitOfLength.KILOMETERS, 0, imperial_distance),
                StatisticSensor(coordinator_stats, data[vehicle], 'yearly', lambda x: x.trip_count, 'yearly_trips', 'mdi:hiking', None, None, 0),
                LastTripSensor(coordinator_stats, data[vehicle]),
            ]
            if Feature.BATTERY_STATUS in data[vehicle].features:
                entities += [
                    EfficiencySensor(coordinator_stats, data[vehicle], 'daily', imperial_distance),
                    EfficiencySensor(coordinator_stats, data[vehicle], 'monthly', imperial_distance),
                ]

        # Extra trip figures and service mileage
        if (Feature.DRIVING_JOURNEY_HISTORY in data[vehicle].features
                and Feature.BATTERY_STATUS not in data[vehicle].features):
            for period in ('daily', 'monthly'):
                entities += [
                    StatisticSensor(coordinator_stats, data[vehicle], period, lambda x: x.total_duration, period + '_duration', 'mdi:timer-outline', SensorDeviceClass.DURATION, UnitOfTime.MINUTES, 0),
                    StatisticSensor(coordinator_stats, data[vehicle], period, lambda x: x.consumed_fuel, period + '_fuel', 'mdi:gas-station', SensorDeviceClass.VOLUME, UnitOfVolume.LITERS, 2),
                    StatisticSensor(coordinator_stats, data[vehicle], period, fuel_per_100km, period + '_consumption', 'mdi:gas-station-outline', None, 'L/100 km', 1, state_class=SensorStateClass.MEASUREMENT),
                    StatisticSensor(coordinator_stats, data[vehicle], period, average_speed, period + '_speed', 'mdi:speedometer', SensorDeviceClass.SPEED, 'km/h', 0, state_class=SensorStateClass.MEASUREMENT),
                ]
            entities += [
                StatisticSensor(coordinator_stats, data[vehicle], 'yearly', lambda x: x.total_duration, 'yearly_duration', 'mdi:timer-outline', SensorDeviceClass.DURATION, UnitOfTime.MINUTES, 0),
                StatisticSensor(coordinator_stats, data[vehicle], 'yearly', lambda x: x.consumed_fuel, 'yearly_fuel', 'mdi:gas-station', SensorDeviceClass.VOLUME, UnitOfVolume.LITERS, 2),
            ]
        for needed, attribute, key in (
                (Feature.MY_CAR_FINDER in data[vehicle].features, 'location_last_updated', 'location_updated'),
                (Feature.LOCK_STATUS_CHECK in data[vehicle].features, 'lock_status_last_updated', 'lock_updated')):
            if needed:
                entities.append(TimestampSensor(coordinator, data[vehicle], attribute, key, 'mdi:clock-check-outline'))
        entities.append(OdometerSensor(coordinator, data[vehicle], imperial_distance))

    def discover(vehicle, add):
        """Add the sensors this vehicle has data for."""
        has_battery = Feature.BATTERY_STATUS in vehicle.features
        if vehicle.notifications is not None:
            add(LastNotificationSensor)
        if has_battery or vehicle.range_hvac_on is not None:
            add(RangeSensor, True, imperial_distance)
        if has_battery:
            add(BatteryLevelSensor)
        if vehicle.charge_time_required_to_full[ChargingSpeed.NORMAL] is not None:
            add(ChargeTimeRequiredSensor, ChargingSpeed.NORMAL)
            add(ChargeTimeRequiredSensor, ChargingSpeed.FAST)
        if vehicle.charge_time_required_to_full[ChargingSpeed.ADAPTIVE] is not None:
            add(ChargeTimeRequiredSensor, ChargingSpeed.ADAPTIVE)
        if vehicle.charge_limit is not None:
            add(ChargeLimitSensor)
        if vehicle.charge_schedules is not None:
            add(ChargeSchedulesSensor)
        if vehicle.range_hvac_off is not None:
            add(RangeSensor, False, imperial_distance)
        if vehicle.fuel_autonomy is not None:
            add(FuelRangeSensor, imperial_distance)
        if vehicle.fuel_quantity is not None and not has_battery:
            add(FuelQuantitySensor)
        if vehicle.fuel_level is not None:
            add(FuelLevelSensor)
        if vehicle.engine_oil_range is not None:
            add(EngineOilRangeSensor, imperial_distance)
        if vehicle.restrictions is not None:
            add(SpeedLimitSensor)
            add(CurfewSensor)
            add(AreaRestrictionSensor)
        if vehicle.tyre_pressures is not None:
            for wheel in ('fl', 'fr', 'rl', 'rr'):
                add(TyrePressureSensor, wheel)
        if vehicle.internal_temperature is not None:
            add(InternalTemperatureSensor)
            add(TemperatureUpdatedSensor)
        if vehicle.external_temperature is not None:
            add(ExternalTemperatureSensor)
        if vehicle.due_mileage is not None:
            add(ServiceMileageSensor, imperial_distance)

    async_discover_entities(config, coordinator, data, async_add_entities, discover, entities)


class BatteryLevelSensor(KamereonEntity, SensorEntity):
    _attr_translation_key = "battery_level"
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, vehicle):
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def state(self):
        """Return the state."""
        return self.vehicle.battery_level

    @property
    def icon(self):
        """Icon of the sensor. Round up to the nearest 10% icon."""
        nearest = math.ceil((self.state or 0) / 10.0) * 10
        if nearest == 0:
            return "mdi:battery-outline"
        elif nearest == 100:
            return "mdi:battery"
        else:
            return "mdi:battery-" + str(nearest)

    @property
    def device_state_attributes(self):
        """Return device specific state attributes."""
        a = KamereonEntity.device_state_attributes.fget(self)
        a.update({
            'battery_capacity': self.vehicle.battery_capacity,
            'battery_level': self.vehicle.battery_level,
        })
        return a


class InternalTemperatureSensor(KamereonEntity, SensorEntity):
    _attr_translation_key = "internal_temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        """Return the state."""
        return self.vehicle.internal_temperature

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:thermometer"

    @property
    def device_state_attributes(self):
        """Return device specific state attributes."""
        a = KamereonEntity.device_state_attributes.fget(self)
        a.update({
            'battery_capacity': self.vehicle.battery_capacity,
            'battery_bar_level': self.vehicle.battery_bar_level,
        })
        return a


class ExternalTemperatureSensor(KamereonEntity, SensorEntity):
    _attr_translation_key = "external_temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        """Return the state."""
        return self.vehicle.external_temperature

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:thermometer"

    @property
    def device_state_attributes(self):
        """Return device specific state attributes."""
        a = KamereonEntity.device_state_attributes.fget(self)
        a.update({
            'battery_capacity': self.vehicle.battery_capacity,
            'battery_bar_level': self.vehicle.battery_bar_level,
        })
        return a


class RangeSensor(KamereonEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator, vehicle, hvac, imperial_distance):
        if imperial_distance:
            self._attr_suggested_unit_of_measurement = UnitOfLength.MILES

        self._attr_translation_key = "range_ac_on" if hvac else "range_ac_off"
        KamereonEntity.__init__(self, coordinator, vehicle)
        self.hvac = hvac

    @property
    def native_value(self):
        """Return the state."""
        val = getattr(self.vehicle, 'range_hvac_{}'.format(
            'on' if self.hvac else 'off'))
        return val

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:map-marker-distance"


class FuelRangeSensor(KamereonEntity, SensorEntity):
    """Distance the vehicle estimates it can still travel on the fuel it has."""
    _attr_translation_key = "fuel_range"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator, vehicle, imperial_distance):
        if imperial_distance:
            self._attr_suggested_unit_of_measurement = UnitOfLength.MILES
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def native_value(self):
        """Return the state."""
        return self.vehicle.fuel_autonomy

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:gas-station"


class FuelQuantitySensor(KamereonEntity, SensorEntity):
    """Fuel currently in the tank."""
    _attr_translation_key = "fuel_quantity"
    _attr_device_class = SensorDeviceClass.VOLUME_STORAGE
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    @property
    def native_value(self):
        """Return the state."""
        return self.vehicle.fuel_quantity

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:fuel"


class FuelLevelSensor(KamereonEntity, SensorEntity):
    """Fuel tank level as a percentage.

    There is no fuel equivalent of SensorDeviceClass.BATTERY, so this is a
    plain percentage sensor.
    """
    _attr_translation_key = "fuel_level"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    @property
    def native_value(self):
        """Return the state."""
        return self.vehicle.fuel_level

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:gauge"


class EngineOilRangeSensor(KamereonEntity, SensorEntity):
    """Distance the vehicle reports before the engine oil is due."""
    _attr_translation_key = "engine_oil_range"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:oil"

    def __init__(self, coordinator, vehicle, imperial_distance):
        if imperial_distance:
            self._attr_suggested_unit_of_measurement = UnitOfLength.MILES
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def native_value(self):
        return self.vehicle.engine_oil_range


def _enabled(vehicle, key):
    return [item for item in (vehicle.restrictions or {}).get(key, []) if item.get('enable')]


class SpeedLimitSensor(KamereonEntity, SensorEntity):
    """Lowest speed limit that is switched on in the app."""
    _attr_translation_key = "speed_limit"
    _attr_device_class = SensorDeviceClass.SPEED
    _attr_native_unit_of_measurement = UnitOfSpeed.KILOMETERS_PER_HOUR
    _attr_icon = "mdi:speedometer"

    @property
    def native_value(self):
        limits = [item.get('parameters', {}).get('speedLimit') for item in _enabled(self.vehicle, 'speedRestrictions')]
        limits = [v for v in limits if isinstance(v, (int, float))]
        return min(limits) if limits else None

    @property
    def extra_state_attributes(self):
        return {'limits': [
            {'id': item.get('id'), 'enabled': item.get('enable'), 'speed_limit': item.get('parameters', {}).get('speedLimit'),
             'repeat': item.get('cyclic'), 'valid_from': item.get('startDate'), 'valid_to': item.get('endDate')}
            for item in (self.vehicle.restrictions or {}).get('speedRestrictions', [])]}


class CurfewSensor(KamereonEntity, SensorEntity):
    """Time window of the first curfew that is switched on, in local time."""
    _attr_translation_key = "curfew"
    _attr_icon = "mdi:clock-alert-outline"

    @staticmethod
    def _local(value):
        # The API gives UTC times such as "19:38Z"
        try:
            hour, minute = value.rstrip('Z').split(':')[:2]
            moment = datetime.now(timezone.utc).replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
            return dt_util.as_local(moment).strftime('%H:%M')
        except (AttributeError, ValueError):
            return None

    @property
    def native_value(self):
        for item in _enabled(self.vehicle, 'curfewRestrictions'):
            parameters = item.get('parameters', {})
            begin, end = self._local(parameters.get('beginTime')), self._local(parameters.get('endTime'))
            if begin and end:
                return f"{begin}-{end}"
        return None

    @property
    def extra_state_attributes(self):
        return {'curfews': [
            {'id': item.get('id'), 'enabled': item.get('enable'), 'begin': self._local(item.get('parameters', {}).get('beginTime')),
             'end': self._local(item.get('parameters', {}).get('endTime')), 'repeat': item.get('cyclic')}
            for item in (self.vehicle.restrictions or {}).get('curfewRestrictions', [])]}


class AreaRestrictionSensor(KamereonEntity, SensorEntity):
    """Number of area limits that are switched on; the zones are attributes."""
    _attr_translation_key = "area_restrictions"
    _attr_icon = "mdi:map-marker-radius"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return len(_enabled(self.vehicle, 'areaRestrictions'))

    @property
    def extra_state_attributes(self):
        zones = []
        for item in (self.vehicle.restrictions or {}).get('areaRestrictions', []):
            parameters = item.get('parameters', {})
            zones.append({
                'id': item.get('id'), 'enabled': item.get('enable'), 'radius_m': parameters.get('radius'),
                'inside': parameters.get('inclusive'), 'latitude': parameters.get('firstLatitude'),
                'longitude': parameters.get('firstLongitude'), 'address': parameters.get('firstAddress'),
                'repeat': item.get('cyclic'), 'valid_from': item.get('startDate'), 'valid_to': item.get('endDate')})
        return {'zones': zones}


class TyrePressureSensor(KamereonEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.PRESSURE
    _attr_native_unit_of_measurement = UnitOfPressure.MBAR
    _attr_suggested_unit_of_measurement = UnitOfPressure.BAR
    _attr_suggested_display_precision = 2
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:car-tire-alert"

    def __init__(self, coordinator, vehicle, wheel):
        self._wheel = wheel
        self._attr_translation_key = "tyre_pressure_" + wheel
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def native_value(self):
        return (self.vehicle.tyre_pressures or {}).get(self._wheel)


class OdometerSensor(KamereonEntity, SensorEntity):
    _attr_translation_key = "odometer"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator, vehicle, imperial_distance):
        if imperial_distance:
            self._attr_suggested_unit_of_measurement = UnitOfLength.MILES

        self._state = None

        KamereonEntity.__init__(self, coordinator, vehicle)

    @callback
    def _handle_coordinator_update(self) -> None:
        new_state = getattr(self.vehicle, "total_mileage")

        # This sometimes goes backwards? So only accept a positive odometer delta
        if new_state is not None and new_state > (self._state or 0):
            self._state = new_state
            self.async_write_ha_state()

    @property
    def native_value(self):
        """Return the state."""
        return self._state

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:counter"


class StatisticSensor(KamereonEntity, SensorEntity):
    def __init__(self, coordinator, vehicle, key, func, translation_key, icon, device_class, unit, precision, imperial_distance=False, state_class=SensorStateClass.TOTAL_INCREASING):
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_display_precision = precision
        # Needed for long-term statistics. Totals restart every day or month.
        self._attr_state_class = state_class
        if imperial_distance:
            self._attr_suggested_unit_of_measurement = UnitOfLength.MILES
        self._attr_translation_key = translation_key
        self._icon = icon
        self._key = key
        self._lambda = func
        self._state = None
        self._attributes = {}
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def native_value(self):
        """Return the state."""
        return self._state

    @property
    def extra_state_attributes(self):
        """Attributes of the sensor."""
        return self._attributes

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._key not in (self.coordinator.data or {}).get(self.vehicle.vin, {}):
            self._state = None
            self.async_write_ha_state()
            return

        summary = self.coordinator.data[self.vehicle.vin][self._key]

        # No summaries yet: a total is 0, a ratio is unknown
        is_total = self._attr_state_class == SensorStateClass.TOTAL_INCREASING
        if len(summary) == 0:
            self._state = 0 if is_total else None
            self.async_write_ha_state()
            return

        # A value that cannot be computed is unknown. Recording 0 would look
        # like a reset to long-term statistics and count the total twice.
        try:
            self._state = self._lambda(summary[0])
        except (TypeError, ZeroDivisionError):
            self._state = None

        self.async_write_ha_state()

    @property
    def icon(self):
        """Icon of the sensor."""
        return self._icon


class KeepUnitMixin:
    """Use the suggested unit also for a sensor that already exists.

    Home Assistant reads it only when it first sees a sensor. A unit chosen by
    the user in the settings of the sensor still comes first.
    """

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        unit = self.suggested_unit_of_measurement
        if unit is None or self.registry_entry is None:
            return
        options = dict(self.registry_entry.options.get("sensor.private", {}))
        if options.get("suggested_unit_of_measurement") != unit:
            options["suggested_unit_of_measurement"] = unit
            er.async_get(self.hass).async_update_entity_options(
                self.entity_id, "sensor.private", options)


class EfficiencySensor(KeepUnitMixin, StatisticSensor):
    """Distance driven with one kWh."""

    def __init__(self, coordinator, vehicle, key, imperial_distance):
        super().__init__(
            coordinator, vehicle, key, lambda x: x.total_distance / x.consumed_electricity,
            f'{key}_efficiency', 'mdi:ev-station', ENERGY_DISTANCE, 'km/kWh', 2,
            state_class=SensorStateClass.MEASUREMENT)
        if imperial_distance and ENERGY_DISTANCE:
            self._attr_suggested_unit_of_measurement = 'mi/kWh'


class ChargeTimeRequiredSensor(KamereonEntity, SensorEntity):
    _attr_translation_key = "charge_time"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_unit_of_measurement = UnitOfTime.HOURS

    CHARGING_SPEED_NAME = {
        ChargingSpeed.FASTEST: '50kw',
        ChargingSpeed.FAST: '6kw',
        ChargingSpeed.NORMAL: '3kw',
        ChargingSpeed.SLOW: '1kw',
        ChargingSpeed.ADAPTIVE: 'adaptive'
    }

    def __init__(self, coordinator, vehicle, charging_speed):
        self.charging_speed = charging_speed
        self._attr_translation_key = "charge_time_" + self.CHARGING_SPEED_NAME[charging_speed]
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def native_value(self):
        """Return the state."""
        return self.vehicle.charge_time_required_to_full[self.charging_speed]

    @property
    def icon(self):
        """Icon of the sensor."""
        return "mdi:battery-clock"


class ChargeLimitSensor(KamereonEntity, SensorEntity):
    """The level at which the car stops charging."""
    _attr_translation_key = "charge_limit"
    _attr_icon = "mdi:battery-lock"
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self):
        return self.vehicle.charge_limit


class ChargeSchedulesSensor(KamereonEntity, SensorEntity):
    """How many charging schedules are switched on."""
    _attr_translation_key = "charge_schedules"
    _attr_icon = "mdi:calendar-clock"

    @property
    def native_value(self):
        schedules = self.vehicle.charge_schedules
        return None if schedules is None else sum(s['active'] for s in schedules)

    @property
    def extra_state_attributes(self):
        return {'mode': self.vehicle.charge_mode, 'schedules': self.vehicle.charge_schedules}


class LastNotificationSensor(KamereonEntity, SensorEntity):
    """Time of the latest notification the vehicle sent.

    The kind and category of the latest notifications are attributes. Their
    text is not exposed, as it can hold addresses.
    """
    _attr_translation_key = "last_notification"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:bell-outline"
    # Keep the rolling list out of the database: it would be stored again at every change
    _unrecorded_attributes = frozenset({'recent'})

    @property
    def native_value(self):
        notifications = self.vehicle.notifications
        return dt_util.parse_datetime(notifications[0]['timestamp']) if notifications else None

    @property
    def extra_state_attributes(self):
        notifications = self.vehicle.notifications or []
        latest = notifications[0] if notifications else {}
        return {
            'key': latest.get('key'),
            'category': latest.get('category'),
            'status': latest.get('status'),
            'recent': notifications[:10],
        }


class TimestampSensor(KamereonEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator, vehicle, attribute, translation_key, icon):
        self._attr_translation_key = translation_key
        self._icon = icon
        KamereonEntity.__init__(self, coordinator, vehicle)
        self.attribute = attribute

    @property
    def icon(self):
        """Icon of the sensor."""
        return self._icon

    @property
    def state(self):
        """Return the state."""
        val = getattr(self.vehicle, self.attribute)
        if val is None:
            return None
        return val.isoformat()


# Models seen to send the temperature of the last trip with the time of now when
# they are woken up while parked. By model code, only where it was verified:
# J12 is the Qashqai.
STAMPS_OLD_TEMPERATURE = ('J12',)


class TemperatureUpdatedSensor(TimestampSensor, RestoreEntity):
    """When the interior temperature last changed.

    Some cars send a new temperature on every trip but leave the timestamp of
    hvac-status at the last refresh asked by hand, so it cannot be used alone.

    On the models of STAMPS_OLD_TEMPERATURE only a new value counts.
    """

    def __init__(self, coordinator, vehicle):
        super().__init__(coordinator, vehicle, 'hvac_status_last_updated',
                         'hvac_updated', 'mdi:clock-check-outline')
        self._temperature = None
        self._changed = None

    @property
    def extra_restore_state_data(self):
        return RestoredExtraData({
            'temperature': self._temperature,
            'changed': self._changed.isoformat() if self._changed else None,
        })

    async def async_added_to_hass(self):
        if (stored := await self.async_get_last_extra_data()) is not None:
            stored = stored.as_dict()
            self._temperature = stored.get('temperature')
            if stored.get('changed'):
                self._changed = datetime.fromisoformat(stored['changed'])
        self._track()
        await super().async_added_to_hass()

    @callback
    def _handle_coordinator_update(self):
        self._track()
        super()._handle_coordinator_update()

    def _track(self):
        temperature = self.vehicle.internal_temperature
        if temperature is None or temperature == self._temperature:
            return
        self._temperature = temperature
        # The latest time the car reported anything is closer to the reading
        # than the time of this fetch, unless it has not moved since.
        reported = self.vehicle.last_updated
        if reported is None or (self._changed and reported <= self._changed):
            reported = datetime.now(timezone.utc)
        self._changed = reported

    @property
    def state(self):
        """Return the state."""
        if self._changed and (self.vehicle.model_code or '').upper().startswith(STAMPS_OLD_TEMPERATURE):
            return self._changed.isoformat()
        times = [
            t if t.tzinfo else t.replace(tzinfo=timezone.utc)
            for t in (self._changed, self.vehicle.hvac_status_last_updated) if t
        ]
        return max(times).isoformat() if times else None


# Extra trip statistics
def fuel_per_100km(summary):
    # No fuel figure means "not provided", not a car that burns nothing
    if not summary.consumed_fuel or not summary.total_distance:
        return None
    return summary.consumed_fuel / summary.total_distance * 100


def average_speed(summary):
    if not summary.total_duration:
        return None
    return summary.total_distance / (summary.total_duration / 60)


class TripCountSensor(StatisticSensor):
    """Trip count, with when the first trip began and the last one ended."""

    @callback
    def _handle_coordinator_update(self) -> None:
        summary = (self.coordinator.data or {}).get(self.vehicle.vin, {}).get(self._key)
        self._attributes = {
            'first_trip_start': summary[0].first_trip_start.isoformat(),
            'last_trip_end': summary[0].last_trip_end.isoformat(),
        } if summary else {}
        super()._handle_coordinator_update()


class LastTripSensor(KamereonEntity, SensorEntity):
    """When the latest trip ended, with the trips of the last days."""
    _attr_translation_key = "last_trip"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:map-marker-check"
    # The list is long and mostly the same every time
    _unrecorded_attributes = frozenset({'recent'})

    @property
    def _trips(self):
        """The trips, or None when the car did not give a list."""
        return (self.coordinator.data or {}).get(self.vehicle.vin, {}).get('trips')

    @property
    def native_value(self):
        return self._trips[-1]['end'] if self._trips else None

    @property
    def extra_state_attributes(self):
        trips = self._trips or []
        return {
            'distance': trips[-1]['distance'] if trips else None,
            'recent': [{'end': t['end'].isoformat(), 'distance': t['distance']} for t in trips],
        }


class ServiceMileageSensor(KeepUnitMixin, KamereonEntity, SensorEntity):
    _attr_translation_key = "service_mileage"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:wrench-clock"

    def __init__(self, coordinator, vehicle, imperial_distance):
        if imperial_distance:
            self._attr_suggested_unit_of_measurement = UnitOfLength.MILES
        KamereonEntity.__init__(self, coordinator, vehicle)

    @property
    def native_value(self):
        return self.vehicle.due_mileage
