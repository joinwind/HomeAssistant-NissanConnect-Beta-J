import logging

from calendar import monthrange
from datetime import timedelta
from types import SimpleNamespace
from time import time
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .const import DOMAIN, DATA_VEHICLES, DEFAULT_INTERVAL_POLL, DEFAULT_INTERVAL_CHARGING, DEFAULT_INTERVAL_STATISTICS, DEFAULT_INTERVAL_FETCH, DATA_COORDINATOR_FETCH, DATA_COORDINATOR_POLL
from .kamereon import Feature, PluggedStatus, ChargingStatus, Period, NissanAuthError, redact_vin

_LOGGER = logging.getLogger(__name__)

TRIP_LIST_DAYS = 10


class VehicleCoordinator(DataUpdateCoordinator):
    """Coordinator that updates each vehicle on its own.

    One car failing must not stop the others from updating, nor make their
    entities unavailable. Failures are tracked per VIN in failed_vins, and
    the update as a whole only fails when every vehicle did.
    """

    def __init__(self, hass, config, **kwargs):
        super().__init__(hass, _LOGGER, **kwargs)
        self._hass = hass
        self._account_id = config['email']
        self._vehicles = hass.data[DOMAIN][self._account_id][DATA_VEHICLES]
        self.failed_vins = set()

    async def _async_update_vehicles(self, update):
        """Run update(vin) for every vehicle, recording which ones failed."""
        failed = set()
        for vin in self._vehicles:
            try:
                await update(vin)
            except NissanAuthError as error:
                raise ConfigEntryAuthFailed("Nissan authentication failed") from error
            except Exception as error:
                _LOGGER.warning("Error communicating with API for #%s: %s",
                                vin[-3:], redact_vin(error, vin))
                failed.add(vin)

        self.failed_vins = failed
        if self._vehicles and failed == set(self._vehicles):
            raise UpdateFailed("Error communicating with API")


class KamereonFetchCoordinator(VehicleCoordinator):
    def __init__(self, hass, config):
        """Coordinator to fetch the latest states."""
        super().__init__(
            hass,
            config,
            name="Update Coordinator",
            update_interval=timedelta(minutes=config.get("interval_fetch", DEFAULT_INTERVAL_FETCH)),
        )

    async def _async_update_data(self):
        """Fetch data from API."""
        async def fetch(vin):
            await self._hass.async_add_executor_job(self._vehicles[vin].fetch_all)

        await self._async_update_vehicles(fetch)

        # Set interval for polling (the other coordinator)
        self._hass.data[DOMAIN][self._account_id][DATA_COORDINATOR_POLL].set_next_interval()

        return True


class KamereonPollCoordinator(VehicleCoordinator):
    def __init__(self, hass, config):
        """Coordinator to poll the car for updates."""
        super().__init__(
            hass,
            config,
            name="Poll Coordinator",
            # This interval is overwritten by _set_next_interval in the first run
            update_interval=timedelta(minutes=15),
        )
        self._config = config
        
        self._pluggednotcharging = {key: 0 for key in self._vehicles}
        self._intervals = {key: 0 for key in self._vehicles}
        self._last_updated = {key: 0 for key in self._vehicles}
        self._force_update = {key: False for key in self._vehicles}

    def update_config(self, config):
        """Use new options, such as the intervals changed in the options flow."""
        self._config = dict(config)

    def set_next_interval(self):
        """Calculate the next update interval."""
        # A negative interval would schedule the next refresh in the past, so the
        # coordinator would refresh in a tight loop. Clamp to 0 (polling disabled).
        interval = max(0, self._config.get("interval", DEFAULT_INTERVAL_POLL))
        interval_charging = max(0, self._config.get("interval_charging", DEFAULT_INTERVAL_CHARGING))
        
        # Get the shortest interval from all vehicles
        for vehicle in self._vehicles:
            # Initially set interval to default
            new_interval = interval

            # EV, decide which time to use based on whether we are plugged in or not
            if Feature.BATTERY_STATUS in self._vehicles[vehicle].features and self._vehicles[vehicle].plugged_in == PluggedStatus.PLUGGED:
                # If we are plugged in but not charging, increment a counter
                if self._vehicles[vehicle].charging != ChargingStatus.CHARGING:
                    self._pluggednotcharging[vehicle] += 1
                else: # If we are plugged in and charging, reset counter
                    self._pluggednotcharging[vehicle] = 0

                # If we haven't hit the counter limit, use the shorter interval
                if self._pluggednotcharging[vehicle] < 5:
                    new_interval = interval_charging

            # Update every minute if HVAC on
            if self._vehicles[vehicle].hvac_status:
                new_interval = 1

            # If the interval has changed, force next update
            if new_interval != self._intervals[vehicle]:
                _LOGGER.debug(f"Changing #{vehicle[-3:]} update interval to {new_interval} minutes")
                self._force_update[vehicle] = True
            
            self._intervals[vehicle] = new_interval
        
        # Set the coordinator to update at the shortest interval
        shortest_interval = min(self._intervals.values())

        # timedelta.seconds drops whole days, so intervals of 24h or more never
        # compared equal here and the timer was re-armed on every call.
        current_interval = (
            self.update_interval.total_seconds() / 60
            if self.update_interval is not None
            else None
        )

        if shortest_interval != current_interval:
            _LOGGER.debug(f"Changing coordinator update interval to {shortest_interval} minutes")
            self.update_interval = timedelta(minutes=shortest_interval)
            self._async_unsub_refresh()
            if self._listeners:
                self._schedule_refresh()

    async def _async_update_data(self):
        """Fetch data from API."""
        async def poll(vehicle):
            time_since_updated = round((time() - self._last_updated[vehicle]) / 60)
            if not self._intervals[vehicle] == 0 and (self._force_update[vehicle] or time_since_updated >= self._intervals[vehicle]):
                _LOGGER.debug("Polling #%s as %d mins have elapsed (interval %d)", vehicle[-3:], time_since_updated, self._intervals[vehicle])
                self._last_updated[vehicle] = int(time())
                self._force_update[vehicle] = False
                await self._hass.async_add_executor_job(self._vehicles[vehicle].refresh)
            else:
                _LOGGER.debug("NOT polling #%s. %d mins have elapsed (interval %d)", vehicle[-3:], time_since_updated, self._intervals[vehicle])

        await self._async_update_vehicles(poll)

        self._hass.async_create_task(self._hass.data[DOMAIN][self._account_id][DATA_COORDINATOR_FETCH].async_refresh())
        return True


class StatisticsCoordinator(VehicleCoordinator):
    def __init__(self, hass, config):
        """Initialise coordinator."""
        super().__init__(
            hass,
            config,
            name="Statistics Coordinator",
            update_interval=timedelta(minutes=config.get("interval_statistics", DEFAULT_INTERVAL_STATISTICS)),
        )

    async def _async_update_data(self):
        """Fetch data from API."""
        output = {}

        async def fetch(vehicle):
            if not Feature.DRIVING_JOURNEY_HISTORY in self._vehicles[vehicle].features:
                return

            output[vehicle] = {
                'daily': await self._hass.async_add_executor_job(self._vehicles[vehicle].fetch_trip_histories, Period.DAILY),
                'monthly': await self._hass.async_add_executor_job(self._vehicles[vehicle].fetch_trip_histories, Period.MONTHLY)
            }
            today = dt_util.utcnow().date()
            # The day and the month are still good without the year
            try:
                output[vehicle]['yearly'] = await self._hass.async_add_executor_job(
                    self._vehicles[vehicle].fetch_trip_histories, Period.MONTHLY, today.replace(month=1, day=1), today)
            except NissanAuthError:
                raise
            except Exception as error:
                _LOGGER.debug("No totals of the year for #%s: %s", vehicle[-3:], redact_vin(error, vehicle))
            # The totals are still good without the list of single trips
            try:
                output[vehicle]['trips'] = await self._hass.async_add_executor_job(
                    self._vehicles[vehicle].fetch_trips, today - timedelta(days=TRIP_LIST_DAYS), today)
            except NissanAuthError:
                raise
            except Exception as error:
                _LOGGER.debug("No trip list for #%s: %s", vehicle[-3:], redact_vin(error, vehicle))

        await self._async_update_vehicles(fetch)

        # Match the UTC periods after fetching, even if a request crossed midnight.
        today = dt_util.utcnow().date()
        last_day = monthrange(today.year, today.month)[1]
        for data in output.values():
            self._select_period(data, 'daily', today, today)
            self._select_period(data, 'monthly', today.replace(day=1), today.replace(day=last_day))
            if 'yearly' in data:
                data['yearly'] = self._sum_months(data['yearly'], today.year)

        return output

    @staticmethod
    def _sum_months(summaries, year):
        """Add up the months. Nissan has a summary of the year too, but on one
        car it stopped in May while those of the months went on."""
        months = {}
        for summary in summaries:
            if summary.start.year != year:
                continue
            # There is one summary per user of the car, and some miss trips
            best = months.get(summary.start)
            if best is None or summary.trip_count > best.trip_count:
                months[summary.start] = summary
        if not months:
            return []

        def total(name):
            values = [getattr(month, name) for month in months.values()]
            return None if None in values else sum(values)

        return [SimpleNamespace(**{name: total(name) for name in (
            'trip_count', 'total_distance', 'total_duration', 'consumed_fuel')})]

    @staticmethod
    def _select_period(data, key, start, end):
        """Keep an empty list for no trips, but omit a period with only mismatched data."""
        if not data[key]:
            return
        matching = [
            summary for summary in data[key]
            if getattr(summary, 'start', None) == start and getattr(summary, 'end', None) == end
        ]
        if matching:
            # There is one summary per user of the car, and some miss trips
            data[key] = [max(matching, key=lambda summary: summary.trip_count)]
        else:
            del data[key]
