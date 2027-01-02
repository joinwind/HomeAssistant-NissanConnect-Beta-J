# Based on work by @mitchellrj and @Tobiaswk
# Portions re-licensed from Apache License, Version 2.0 with permission

import base64
import collections
import datetime
import hashlib
from html.parser import HTMLParser
import json
import logging
import re
import secrets
import threading
from typing import List
from urllib.parse import parse_qs, urljoin, urlparse
import requests
import time
from oauthlib.oauth2 import TokenExpiredError
from requests_oauthlib import OAuth2Session
from .kamereon_const import *

_LOGGER = logging.getLogger(__name__)

# Curfew, zone and speed alerts, with the older and the renumbered IDs
RESTRICTION_SERVICES = {'98', '281', '282', '884', '893', '894'}

# Path, name in the answer, and how many the app allows of each kind of limit
RESTRICTION_KINDS = {
    'speed': ('speed_restrictions', 'speedRestrictions', 3),
    'curfew': ('curfew_restrictions', 'curfewRestrictions', 1),
    'area': ('area_restrictions', 'areaRestrictions', 3),
}
# The values that tell whether a limit was changed
RESTRICTION_VALUES = {'speedLimit', 'beginTime', 'endTime', 'radius', 'inclusive', 'firstLatitude', 'firstLongitude'}

# Renumbered services the integration uses, see Vehicle.__init__
RENUMBERED_SERVICES = {'874', '878', '883', '886', '891'}

# Where an electric car may keep its charging schedules, the first that answers
# is used. A Leaf 2026 refuses the first (403) and answers on the second.
CHARGE_SCHEDULE_PATHS = ('ev/settings', 'charging-settings')
WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')

# The connected car platform with the renumbered services, as in ccsGen
CCS2 = '1'

# The states in which a command sent to the car is over
FINAL_ACTION_STATUSES = ('COMPLETED', 'REJECTED', 'CANCELLED', 'TIMEOUT')

# Cockpit API versions to try, in order. Renault-derived gateways (the RVG
# fitted to the Townstar and the new Micra) only implement v2 and answer v1
# with "Not supported Feature"; every other car is still served by v1.
COCKPIT_VERSIONS = ('v1', 'v2')

REQUEST_TIMEOUT = 30
# Sent as a distance in km when there is none: the end of a 16 bit number
NO_DISTANCE = 65534

# How many consecutive errored battery-status responses to tolerate from a
# vehicle that does not advertise BATTERY_STATUS before giving up on the
# endpoint. Deliberately not 1, so a transient outage does not cost an ICE
# vehicle its range until Home Assistant restarts.
BATTERY_STATUS_ERROR_LIMIT = 3

_registry = {
    USERS: {},
    VEHICLES: {},
    CATEGORIES: {},
    NOTIFICATION_RULES: {},
    NOTIFICATION_TYPES: {},
    NOTIFICATION_CATEGORIES: {},
}

NotificationType = collections.namedtuple('NotificationType', ['key', 'title', 'message', 'category'])
NotificationCategory = collections.namedtuple('Category', ['key', 'title'])


def _same_value(actual, wanted):
    """Compare what Nissan lists with what was sent, which it may round."""
    if isinstance(wanted, float) and isinstance(actual, (int, float)):
        return abs(actual - wanted) < 0.001
    return actual == wanted


def _shape(value):
    """The names of the fields and the types of the values, without the values."""
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shape(item) for item in value[:1]]
    return type(value).__name__


def redact_vin(text, vin):
    """Shorten every occurrence of vin in text to its last three characters.

    Request errors carry the URL, and every car URL contains the full VIN.
    Logs get pasted into public issues, so only the tail may appear in them.
    """
    return re.sub(re.escape(vin), '***' + vin[-3:], str(text), flags=re.IGNORECASE)


class _LoginFormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self._form = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form':
            self._form = {
                'action': attributes.get('action'),
                'method': attributes.get('method', 'get').lower(),
                'inputs': {}
            }
        elif tag == 'input' and self._form is not None:
            name = attributes.get('name')
            if name:
                self._form['inputs'][name] = attributes.get('value', '')

    def handle_endtag(self, tag):
        if tag == 'form' and self._form is not None:
            self.forms.append(self._form)
            self._form = None

    @property
    def login_form(self):
        for form in self.forms:
            inputs = form['inputs']
            if 'sessionDataKey' in inputs and 'password' in inputs:
                return form
        return None

class Notification:

    @property
    def vehicle(self):
        return _registry[VEHICLES][self.vin]

    @property
    def user_id(self):
        return self.vehicle.user_id

    @property
    def session(self):
        return self.vehicle.session

    def __init__(self, data, language, vin):
        self.language = language
        self.vin = vin
        self.id = data['notificationId']
        self.title = data['messageTitle']
        self.subtitle = data['messageSubtitle']
        self.description = data['messageDescription']
        self.category = NotificationCategoryKey(data['categoryKey'])
        self.rule_key = NotificationRuleKey(data['ruleKey'])
        self.notification_key = NotificationTypeKey(data['notificationKey'])
        self.priority = NotificationPriority(data['priority'])
        self.state = NotificationStatus(data['status'])
        t = datetime.datetime.strptime(data['timestamp'].split('.')[0], '%Y-%m-%dT%H:%M:%S')
        if '.' in data['timestamp']:
            fraction = data['timestamp'][20:-1]
            t = t.replace(microsecond=int(fraction) * 10**(6-len(fraction)))
        self.time = t
        # List of {'name': 'N', 'type': 'T', 'value': 'V'}
        self.data = data['data']
        # future use maybe? empty dict
        self.metadata = data['metadata']

    def __str__(self):
        # title is kinda useless, subtitle has better content
        return '{}: {}'.format(self.time, self.subtitle)

    def fetch_details(self, language: Language=None):
        if language is None:
            language = self.language
        resp = self._get(
            '{}v2/notifications/users/{}/vehicles/{}/notifications/{}'.format(
                self.session.settings['notifications_base_url'],
                self.user_id, self.vin, self.id
            ),
            params={'langCode': language.value}
        )
        return resp


class NissanAuthError(RuntimeError):
    """Raised when Nissan rejects the credentials themselves."""


class RefreshInProgressError(RuntimeError):
    """Raised when a vehicle refresh is already in progress."""


class KamereonSession:

    tenant = None
    copy_realm = None
    unique_id = None

    def __init__(self, region, unique_id=None):
        self.settings = SETTINGS_MAP[self.tenant][region]
        self.session = requests.session()
        self._oauth = None
        self._user_id = None
        self._kamereon_refresh_token = None
        self.unique_id = unique_id

    @staticmethod
    def _generate_pkce_pair():
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode('ascii')).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
        return verifier, challenge

    def _is_auth_url(self, url):
        try:
            expected = urlparse(self.settings['auth_base_url'])
            parsed = urlparse(url)
            return (
                parsed.scheme == 'https'
                and parsed.hostname == expected.hostname
                and (parsed.port or 443) == (expected.port or 443)
            )
        except ValueError:
            return False

    @staticmethod
    def _parse_token_response(response, token_name, require_id_token=False):
        try:
            data = response.json()
        except ValueError as error:
            raise RuntimeError(f"Invalid {token_name} response") from error

        if not response.ok or data.get('error') or not data.get('access_token'):
            raise RuntimeError(f"Unable to obtain {token_name}")
        if require_id_token and not data.get('id_token'):
            raise RuntimeError(f"Missing ID token in {token_name} response")
        return data

    def _authorization_code(self, username, password):
        verifier, challenge = self._generate_pkce_pair()
        state = secrets.token_urlsafe(32)
        try:
            response = self.session.get(
                urljoin(self.settings['auth_base_url'], 'oauth2/authorize'),
                params={
                    'response_type': 'code',
                    'redirect_uri': self.settings['redirect_uri'],
                    'client_id': self.settings['client_id'],
                    'state': state,
                    'scope': self.settings['scope'],
                    'code_challenge': challenge,
                    'code_challenge_method': 'S256',
                    'locale': self.settings['auth_locale'],
                    'brand': self.settings['auth_brand'],
                    'client': self.settings['auth_client'],
                },
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException:
            raise RuntimeError("Unable to contact Nissan login") from None
        response = self._follow_login_redirects(response)

        parser = _LoginFormParser()
        parser.feed(response.text)
        form = parser.login_form
        if form is None or not form['action']:
            raise RuntimeError("Nissan login form is unavailable")

        login_data = dict(form['inputs'])
        login_region = login_data.get('regionCode', '')
        login_data.update({
            'userName': username,
            'username': (
                f"{login_region}/{username}" if login_region else username
            ),
            'password': password,
        })
        form_url = urljoin(response.url, form['action'])
        if not self._is_auth_url(form_url):
            raise RuntimeError("Unexpected Nissan login form target")
        form_origin = urlparse(form_url)
        try:
            response = self.session.post(
                form_url,
                data=login_data,
                headers={
                    'Origin': f"{form_origin.scheme}://{form_origin.netloc}",
                    'Referer': response.url,
                },
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException:
            raise RuntimeError("Unable to submit Nissan login") from None

        callback_url = self._follow_authorization_redirects(response)
        callback = urlparse(callback_url)
        expected_callback = urlparse(self.settings['redirect_uri'])
        if (callback.scheme, callback.netloc) != (
                expected_callback.scheme, expected_callback.netloc):
            raise RuntimeError("Unexpected Nissan login callback")

        callback_data = parse_qs(callback.query)
        if callback_data.get('state', [None])[0] != state:
            raise RuntimeError("Invalid Nissan login state")
        code = callback_data.get('code', [None])[0]
        if not code:
            raise NissanAuthError("Invalid credentials")
        return code, verifier

    def _follow_login_redirects(self, response):
        for _ in range(10):
            if response.is_redirect or response.is_permanent_redirect:
                location = response.headers.get('Location')
                if not location:
                    break
                target = urljoin(response.url, location)
                if not self._is_auth_url(target):
                    raise RuntimeError("Unexpected Nissan login redirect")
                try:
                    response = self.session.get(
                        target, allow_redirects=False, timeout=REQUEST_TIMEOUT)
                except requests.RequestException:
                    raise RuntimeError("Unable to load Nissan login") from None
                continue
            if response.ok and self._is_auth_url(response.url):
                return response
            break
        raise RuntimeError("Unable to load Nissan login")

    def _follow_authorization_redirects(self, response):
        expected_callback = urlparse(self.settings['redirect_uri'])
        for _ in range(10):
            if response.is_redirect or response.is_permanent_redirect:
                location = response.headers.get('Location')
                if not location:
                    break
                target = urljoin(response.url, location)
                parsed_target = urlparse(target)
                if (parsed_target.scheme, parsed_target.netloc) == (
                        expected_callback.scheme, expected_callback.netloc):
                    return target
                if not self._is_auth_url(target):
                    raise RuntimeError("Unexpected Nissan authorization redirect")
                try:
                    response = self.session.get(
                        target, allow_redirects=False, timeout=REQUEST_TIMEOUT)
                except requests.RequestException:
                    raise RuntimeError(
                        "Unable to complete Nissan login") from None
                continue

            if response.ok:
                parser = _LoginFormParser()
                parser.feed(response.text)
                if parser.login_form is not None:
                    raise NissanAuthError("Invalid credentials")
            break

        raise RuntimeError("Nissan login did not return an authorization code")

    def _exchange_wso2_token(self, code, verifier):
        response = self.session.post(
            urljoin(self.settings['auth_base_url'], 'oauth2/token'),
            data={
                'redirect_uri': self.settings['redirect_uri'],
                'grant_type': 'authorization_code',
                'client_id': self.settings['client_id'],
                'code': code,
                'code_verifier': verifier,
                'scope': self.settings['scope'],
            },
            allow_redirects=False,
            timeout=REQUEST_TIMEOUT,
        )
        return self._parse_token_response(
            response, 'Nissan OneID token', require_id_token=True)

    def _exchange_kamereon_token(self, wso2_id_token):
        response = self.session.post(
            urljoin(self.settings['user_base_url'], 'v1/oauth2/access_token'),
            params={'platform': self.settings['auth_platform']},
            headers={
                'Authorization': wso2_id_token,
                'Content-Type': 'application/vnd.api+json',
            },
            allow_redirects=False,
            timeout=REQUEST_TIMEOUT,
        )
        return self._parse_token_response(response, 'Kamereon token')

    def _install_kamereon_token(self, token):
        expires_in = int(token.get('expires_in', 3600))
        refresh_token = token.get('refresh_token') or self._kamereon_refresh_token
        oauth_token = {
            'access_token': token['access_token'],
            'token_type': token.get('token_type', 'Bearer'),
            'expires_in': expires_in,
            'expires_at': time.time() + expires_in,
        }
        if refresh_token:
            oauth_token['refresh_token'] = refresh_token
        self._kamereon_refresh_token = refresh_token
        self._oauth = OAuth2Session(
            client_id=self.settings['client_id'],
            token=oauth_token,
        )

    def _refresh_kamereon_token(self):
        if not self._kamereon_refresh_token:
            raise RuntimeError("No Kamereon refresh token available")
        response = self.session.post(
            urljoin(self.settings['user_base_url'], 'v1/oauth2/refresh-token'),
            params={'platform': self.settings['auth_platform']},
            headers={
                'Authorization': self._kamereon_refresh_token,
                'Content-Type': 'application/vnd.api+json',
            },
            data=json.dumps({'scope': self.settings['kamereon_scope']}),
            allow_redirects=False,
            timeout=REQUEST_TIMEOUT,
        )
        self._install_kamereon_token(
            self._parse_token_response(response, 'Kamereon refresh token'))

    def _refresh_authentication(self):
        try:
            self._refresh_kamereon_token()
        except Exception as error:
            _LOGGER.debug("Kamereon token refresh failed, logging in again: %s", error)
            self.login()

    def login(self, username=None, password=None):
        if username is not None and password is not None:
            self._username = username
            self._password = password

        try:
            username = self._username
            password = self._password
        except AttributeError as error:
            raise RuntimeError("Credentials are required") from error

        self.session = requests.session()
        code, verifier = self._authorization_code(username, password)
        wso2_token = self._exchange_wso2_token(code, verifier)
        self._install_kamereon_token(
            self._exchange_kamereon_token(wso2_token['id_token']))

    def request(self, method, url, **kwargs):
        kwargs.setdefault('timeout', REQUEST_TIMEOUT)
        for attempt in range(2):
            try:
                response = self.oauth.request(method, url, **kwargs)
            except TokenExpiredError:
                if attempt == 1:
                    raise
                self._refresh_authentication()
                continue
            if response.status_code != 401:
                return response
            if attempt == 0:
                self._refresh_authentication()
        raise TokenExpiredError()

    @property
    def oauth(self):
        if self._oauth is None:
            raise RuntimeError('No access token set, you need to log in first.')
        return self._oauth

    def drop_idle_connections(self):
        """Close the pooled connections, so the next request opens a new one."""
        if self._oauth is not None:
            self._oauth.close()

    @property
    def user_id(self):
        if not self._user_id:
            resp = self.request(
                'GET',
                '{}v1/users/current'.format(self.settings['user_adapter_base_url'])
            )
            self._user_id = resp.json()['userId']
            _registry[USERS][self._user_id] = self
        return self._user_id

    def register_push(self, token, device_id, app_name):
        """Add this installation to the devices that get the push messages."""
        self._push_request('PUT', '', json.dumps({
            'deviceType': 'android',
            'projectName': app_name,
            'fcmToken': token,
            'deviceId': device_id,
        }))

    def unregister_push(self, device_id):
        """Remove only this installation. The phones keep their messages."""
        self._push_request('DELETE', f'/device/{device_id}')

    def _push_request(self, method, path, data=None):
        resp = self.request(
            method,
            '{}v1/fcm-token/users/{}{}'.format(
                self.settings['notifications_base_url'], self.user_id, path),
            headers={'Content-Type': 'application/json'},
            data=data,
        )
        # Already gone is as good as deleted
        if not resp.ok and not (method == 'DELETE' and resp.status_code == 404):
            raise RuntimeError(f'Push registration refused: HTTP {resp.status_code}')

    def fetch_vehicles(self):
        resp = self.request(
            'GET',
            '{}v5/users/{}/cars'.format(self.settings['user_base_url'], self.user_id)
        )
        vehicles = []
        for vehicle_data in resp.json()['data']:
            vehicle = Vehicle(vehicle_data, self.user_id)
            vehicles.append(vehicle)
            _registry[VEHICLES][vehicle.vin] = vehicle
        return vehicles


class NCISession(KamereonSession):

    tenant = 'nissan'
    copy_realm = 'P_NCB'


class Vehicle:

    def __repr__(self):
        return '<{} {}>'.format(self.__class__.__name__, self.vin)

    def __str__(self):
        return self.vin

    @property
    def session(self):
        return _registry[USERS][self.user_id]

    def __init__(self, data, user_id):
        self._refresh_fetch_lock = threading.Lock()
        self._cockpit_version = None
        self._battery_status_supported = True
        self._battery_status_errors = 0
        self._battery_version = None
        # The numbers as Nissan sends them, for the diagnostics file
        self.charging_status_raw = None
        self.plug_status_raw = None
        # The highest level the car charges to, in percent
        self.charge_limit = None
        self.charge_mode = None
        self.charge_schedules = None
        # What each charging read answered, for the diagnostics file: the
        # status, and the names and types of the fields without their values
        self.charging_reads = {}

        self.user_id = user_id
        self.vin = data['vin'].upper()
        self.features = []
        declared = set()
        # Active services the integration has no use for. Only their numbers:
        # they end up in the diagnostics file.
        self.unknown_service_ids = []

        # Try to parse every feature, but dont fail if we dont recognise one
        for u in data.get('services', []):
            if u['activationState'] == "ACTIVATED":
                declared.add(str(u['id']))
                try:
                    self.features.append(Feature(str(u['id'])))
                except ValueError:
                    _LOGGER.debug(f"Unknown feature {str(u['id'])}")
                    if str(u['id']) not in RENUMBERED_SERVICES | RESTRICTION_SERVICES:
                        self.unknown_service_ids.append(str(u['id']))
        
        _LOGGER.debug("Active features: %s", self.features)

        self.can_generation = data.get('canGeneration')
        ccs_generation = data.get('ccsGen')
        self.ccs_generation = None if ccs_generation is None else str(ccs_generation)
        # 878 is remote lock and unlock, 886 the remote status check: the app
        # asks for both
        self._has_remote_lock_services = {'878', '886'} <= declared
        self.color = data.get('color')
        self.energy = data.get('energy')
        self.vehicle_gateway = data.get('carGateway')
        self.battery_code = data.get('batteryCode')
        self.engine_type = data.get('engineType')
        self.first_registration_date = data.get('firstRegistrationDate')
        self.ice_or_ev = data.get('iceEvFlag')
        self.model_name = data.get('modelName')
        self.model_code = data.get('modelCode')
        self.model_year = data.get('modelYear')
        # Recent models (Qashqai 2025, Patrol Y63) report a renumbered service
        # catalog with no names. The numbers below follow the service names
        # the NissanConnect app itself uses for them: 874 car location, 886
        # remote status check, 883 horn and lights, 891 driving history. See
        # issue #89 and PR #111. The temperature endpoint has no ID of its
        # own, so it follows the remote status check, which the app uses to
        # show the climate status.
        if Feature.MY_CAR_FINDER not in self.features:
            renumbered = {'874': Feature.MY_CAR_FINDER, '886': Feature.LOCK_STATUS_CHECK,
                          '883': Feature.HORN_AND_LIGHTS}
            found = [f for i, f in renumbered.items() if i in declared]
            if '886' in declared:
                found.append(Feature.TEMPERATURE)
                if '891' in declared:
                    found.append(Feature.DRIVING_JOURNEY_HISTORY)
            for feature in found:
                if feature not in self.features:
                    self.features.append(feature)
            if found:
                _LOGGER.debug("Features from renumbered catalog: %s", found)
        # The renumbered catalog has no number for the battery. Whether Nissan
        # lists the service decides how an error is handled, see
        # fetch_battery_status.
        self._battery_declared = Feature.BATTERY_STATUS in self.features
        if self.is_electric and not self._battery_declared:
            self.features.append(Feature.BATTERY_STATUS)
        self.nickname = data.get('nickname')
        self.phase = data.get('phase')
        self.picture_url = data.get('pictureURL')
        self.privacy_mode = data.get('privacyMode')
        self.registration_number = data.get('registrationNumber')
        self.battery_capacity = None
        self.battery_level = None
        self.battery_temperature = None
        self.battery_bar_level = None
        self.instantaneous_power = None
        self.charging_speed = None
        self.charge_time_required_to_full = {
            ChargingSpeed.FAST: None,
            ChargingSpeed.NORMAL: None,
            ChargingSpeed.SLOW: None,
            ChargingSpeed.ADAPTIVE: None
        }
        self.range_hvac_off = None
        self.range_hvac_on = None
        self.charging = None
        self.plugged_in = None
        self.plugged_in_time = None
        self.unplugged_time = None
        self.battery_status_last_updated = None
        self.location = None
        self.location_last_updated = None
        self.combustion_fuel_unit_cost = None
        self.electricity_unit_cost = None
        self.external_temperature = None
        self.internal_temperature = None
        self.hvac_status = None
        self.next_hvac_start_date = None
        self.next_target_temperature = None
        self.hvac_status_last_updated = None
        self.tyre_pressures = None
        self.tyre_warning = None
        self.health_status_last_updated = None
        self.windows = None
        self.door_locks = None
        self.engine_oil_range = None
        self._health_answers = None
        self.restrictions = None
        # The car takes one change of the limits at a time
        self._restrictions_lock = threading.Lock()
        # Without one of these services the limits answer 403 on every update
        self.restrictions_available = any(
            str(u.get('id')) in RESTRICTION_SERVICES and u.get('activationState') == 'ACTIVATED'
            for u in data.get('services', []))
        self.door_status = {
            Door.FRONT_LEFT: None,
            Door.FRONT_RIGHT: None,
            Door.REAR_LEFT: None,
            Door.REAR_RIGHT: None,
            Door.HATCH: None
        }
        self.lock_status = None
        self.lock_status_last_updated = None
        self.eco_score = None
        self.engine_hood = None
        self.hazard_lamps = None
        self.warning_lamps = None
        self.fuel_autonomy = None
        self.fuel_consumption = None
        self.fuel_economy = None
        self.fuel_level = None
        self.fuel_low_warning = None
        self.notifications = None
        self.fuel_quantity = None
        self.mileage = None
        self.total_mileage = None
        self.due_mileage = None

    def _request(self, method, url, headers=None, params=None, data=None, max_retries=3):
        for attempt in range(max_retries):
            try:
                return self.session.request(
                    method, url, headers=headers, params=params, data=data)
            except requests.RequestException as e:
                # Only transport errors are worth another go. Anything else -
                # bad credentials, a 401 that survived a fresh login - would
                # fail the same way again, and each retry costs a full login.
                _LOGGER.debug("Request failed on attempt %d of %d: %s",
                              attempt + 1, max_retries, redact_vin(e, self.vin))
                if attempt == max_retries - 1:  # Exhausted retries
                    raise
                time.sleep(2 ** attempt)  # Exponential backoff on retry

        raise RuntimeError("Max retries reached, but the request could not be completed.")

    def _get(self, url, headers=None, params=None):
        return self._request('GET', url, headers=headers, params=params)

    def _post(self, url, data=None, headers=None):
        # POSTs act on the car (horn, climate, charging, wake-ups). A timeout
        # does not mean the command was not delivered, so never resend it.
        # With a single attempt it must not go out on a pooled connection:
        # the gateway resets the ones that sat idle since the last fetch, and
        # the command would fail without having been sent.
        self.session.drop_idle_connections()
        return self._request('POST', url, headers=headers, data=data, max_retries=1)

    def refresh(self):
        # As in fetch_all, a refused location (privacy mode, or a car without
        # that service) must not stop the rest of the refresh.
        try:
            self.refresh_location()
        except NissanAuthError:
            raise
        except Exception as error:
            _LOGGER.warning("refresh_location failed for #%s: %s", self.vin[-3:],
                            redact_vin(error, self.vin))
        self.refresh_battery_status()
        # Also ask the car to report its climate state. Without
        # this, a climate session that ends on its own is never picked up and
        # hvac_status stays "on" (which also keeps polling at once a minute).
        if Feature.CLIMATE_ON_OFF in self.features:
            try:
                self.refresh_hvac_status()
            except NissanAuthError:
                raise
            except Exception as error:
                _LOGGER.debug("refresh_hvac_status failed for #%s: %s", self.vin[-3:],
                              redact_vin(error, self.vin))

    @property
    def last_updated(self):
        timestamps = [
            self.battery_status_last_updated,
            self.location_last_updated,
            self.hvac_status_last_updated,
            self.lock_status_last_updated,
        ]
        return max(
            (
                t if t.tzinfo is not None
                else t.replace(tzinfo=datetime.timezone.utc)
                for t in timestamps if t is not None
            ),
            default=None,
        )

    def fetch_all(self):
        try:
            self.fetch_notifications_summary()
        except NissanAuthError:
            raise
        except Exception as error:
            _LOGGER.warning("fetch_notifications_summary failed for #%s, keeping the other data: %s",
                          self.vin[-3:], redact_vin(error, self.vin))
        self.fetch_battery_status()
        # The battery is the one the integration cannot do without. The rest
        # is optional: a car with its privacy mode on answers 403 for the
        # location, and that must not stop the other data from loading.
        # The lamps and the tyres come from the same report: ask for it once
        self._health_answers = {}
        try:
            self.fetch_warning_lamps()
        except NissanAuthError:
            raise
        except Exception as error:
            _LOGGER.warning("fetch_warning_lamps failed for #%s, keeping the other data: %s",
                          self.vin[-3:], redact_vin(error, self.vin))
        for fetch in (self.fetch_cockpit, self.fetch_location,
                      self.fetch_hvac_status, self.fetch_lock_status,
                      self.fetch_health_status, self.fetch_vehicle_status,
                      self.fetch_restrictions, self.fetch_charge_limit,
                      self.fetch_charge_schedules):
            try:
                fetch()
            except NissanAuthError:
                raise
            except Exception as error:
                _LOGGER.warning("%s failed for #%s, keeping the other data: %s",
                              fetch.__name__, self.vin[-3:],
                              redact_vin(error, self.vin))
        self._health_answers = None

    def refresh_fetch(self, check_interval=10, max_attempts=5):
        """Wake the vehicle and update data repeatedly until new data is fetched or timeout is reached."""
        if check_interval < 0:
            raise ValueError('check_interval must not be negative')
        if max_attempts < 1:
            raise ValueError('max_attempts must be at least 1')

        if not self._refresh_fetch_lock.acquire(blocking=False):
            raise RefreshInProgressError(
                "An update is already in progress for this vehicle"
            )

        try:
            self.fetch_all()
            previous_last_updated = self.last_updated
            self.refresh()

            for _ in range(max_attempts):
                time.sleep(check_interval)
                self.fetch_all()
                if self.last_updated != previous_last_updated:
                    return True
            return False
        finally:
            self._refresh_fetch_lock.release()

    def refresh_location(self):
        if Feature.MY_CAR_FINDER not in self.features:
            return
        
        resp = self._post(
            '{}v1/cars/{}/actions/refresh-location'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {'type': 'RefreshLocation'}
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def fetch_notifications_summary(self):
        """Fetch the kind, category, status and time of the latest notifications.

        Served by the same host as the vehicle list. Only those four fields
        are kept: the title, text and data of a notification can hold
        addresses.
        """
        resp = self._get(
            '{}v1/notifications/users/{}/vehicles/{}'.format(self.session.settings['user_base_url'], self.user_id, self.vin)
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        messages = ((body.get('data') or {}).get('attributes') or {}).get('messages') or []
        notifications = [
            {'key': m.get('notificationKey'), 'category': m.get('categoryKey'),
             'status': m.get('status'), 'timestamp': m.get('timestamp')}
            for m in messages if isinstance(m, dict) and m.get('timestamp')
        ]
        notifications.sort(key=lambda n: n['timestamp'], reverse=True)
        self.notifications = notifications

    def fetch_location(self):
        if Feature.MY_CAR_FINDER not in self.features:
            return
        
        resp = self._get(
            '{}v1/cars/{}/location'.format(self.session.settings['car_adapter_base_url'], self.vin),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        location_data = body['data']['attributes']
        self.location = (location_data['gpsLatitude'], location_data['gpsLongitude'])
        self.location_last_updated = datetime.datetime.fromisoformat(location_data['lastUpdateTime'].replace('Z','+00:00'))

    def refresh_lock_status(self):
        resp = self._post(
            '{}v1/cars/{}/actions/refresh-lock-status'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {'type': 'RefreshLockStatus'}
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def fetch_lock_status(self):
        if Feature.LOCK_STATUS_CHECK not in self.features:
            return
        resp = self._get(
            '{}v1/cars/{}/lock-status'.format(self.session.settings['car_adapter_base_url'], self.vin),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        lock_data = body['data']['attributes']
        # A door the car does not report stays unknown. "closed" would claim
        # something Nissan did not say.
        for door, key in ((Door.FRONT_LEFT, 'doorStatusFrontLeft'), (Door.FRONT_RIGHT, 'doorStatusFrontRight'),
                          (Door.REAR_LEFT, 'doorStatusRearLeft'), (Door.REAR_RIGHT, 'doorStatusRearRight'),
                          (Door.HATCH, 'hatchStatus')):
            value = lock_data.get(key)
            self.door_status[door] = LockStatus(value) if value in ('open', 'closed') else None
        self.engine_hood = lock_data.get('engineHoodStatus')
        self.hazard_lamps = lock_data.get('hazardLampStatus')
        lock_status = lock_data.get('lockStatus')
        self.lock_status = LockStatus(lock_status) if lock_status else None
        self.lock_status_last_updated = datetime.datetime.fromisoformat(lock_data['lastUpdateTime'].replace('Z','+00:00'))

    def _fetch_health_report(self, section):
        """Return the vehicle health report, with its sections at the top level.

        Version 4.4.0 of the MyNISSAN app only uses v2 of this endpoint, so it
        is tried first. v1 is used when v2 fails or does not have the section.
        """
        report = None
        try:
            # A single attempt: v1 is the second one
            report = self._flatten_health_report(self._get_health_status('v2', max_retries=1))
        except NissanAuthError:
            raise
        except Exception as error:
            _LOGGER.debug("health-status v2 failed for #%s, trying v1: %s",
                          self.vin[-3:], redact_vin(error, self.vin))
        if report is not None:
            if isinstance(report.get(section), dict):
                _LOGGER.debug("health-status v2 has %s for #%s", section, self.vin[-3:])
                return report
            _LOGGER.debug("health-status v2 has no %s for #%s, trying v1",
                          section, self.vin[-3:])
        try:
            return self._get_health_status('v1')
        except NissanAuthError:
            raise
        except Exception:
            # v2 answered: the car just does not report this section
            if report:
                return report
            raise

    def _get_health_status(self, version, max_retries=3):
        """Return the answer of a version, asking only once during fetch_all."""
        answers = self._health_answers
        if answers is None:
            return self._request_health_status(version, max_retries)
        if version not in answers:
            try:
                answers[version] = self._request_health_status(version, max_retries)
            except NissanAuthError:
                raise
            except Exception as error:
                answers[version] = error
        if isinstance(answers[version], Exception):
            raise answers[version]
        return answers[version]

    def _request_health_status(self, version, max_retries):
        resp = self._request(
            'GET',
            '{}{}/cars/{}/health-status'.format(self.session.settings['user_base_url'], version, self.vin),
            headers={'Content-Type': 'application/vnd.api+json'},
            params={'canGen': self.can_generation},
            max_retries=max_retries
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    @staticmethod
    def _flatten_health_report(body):
        """Give a v2 report the layout of v1.

        v2 keeps the lamps and the time under healthStatus, and wraps the
        values of each section in "attributes".
        """
        report = {}
        for part in (body, body.get('healthStatus')):
            if not isinstance(part, dict):
                continue
            for key in ('tyrePressure', 'malfunctionIndicatorLamps'):
                value = part.get(key)
                if isinstance(value, dict):
                    value = value.get('attributes', value)
                if value:
                    report[key] = value
            if part.get('lastUpdateTime'):
                report['lastUpdateTime'] = part['lastUpdateTime']
        return report

    def fetch_health_status(self):
        """Fetch the vehicle health report: tyre pressures and warning lamps.

        Served by the same host as the vehicle list. Cars without it answer
        with an error, which leaves the values unset.
        """
        body = self._fetch_health_report('tyrePressure')
        # Tyre pressures are reported in millibar (2520 for 2.52 bar)
        tyres = body.get('tyrePressure')
        if isinstance(tyres, dict):
            # Negative numbers mean "absent" (-1) or "unknown" (-2)
            pressures = {
                wheel: tyres.get(wheel + 'Pressure') for wheel in ('fl', 'fr', 'rl', 'rr')
            }
            self.tyre_pressures = {
                wheel: None if value is None or value < 0 else value
                for wheel, value in pressures.items()
            }
            self.tyre_warning = any(
                (tyres.get(wheel + 'Status') or 0) > 0 for wheel in ('fl', 'fr', 'rl', 'rr')
            )
        last_update = body.get('lastUpdateTime')
        if last_update:
            self.health_status_last_updated = datetime.datetime.fromisoformat(last_update.replace('Z', '+00:00'))

    def fetch_vehicle_status(self):
        """Fetch windows and the lock state of each door from the vehicle status.

        Served by the same host as the health report. Values the car does not
        support (for example the sunroof of a car without one) are "invalid"
        and are left out.
        """
        resp = self._get(
            '{}v1/cars/{}/vehicle-status'.format(self.session.settings['user_base_url'], self.vin),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        data = (body.get('lockStatus') or {}).get('attributes') or {}
        windows = {
            key: data.get('windowStatus' + name)
            for key, name in (('fl', 'FrontLeft'), ('fr', 'FrontRight'), ('rl', 'RearLeft'), ('rr', 'RearRight'))
        }
        self.windows = {k: v for k, v in windows.items() if v in ('open', 'closed')} or None
        locks = {
            key: data.get(name)
            for key, name in (('driver', 'doorLockStatusDriver'), ('passenger', 'doorLockStatusPassenger'),
                              ('rear_left', 'doorLockStatusRearLeft'), ('rear_right', 'doorLockStatusRearRight'),
                              ('trunk', 'trunkLockStatus'))
        }
        self.door_locks = {k: v for k, v in locks.items() if v in ('locked', 'unlocked')} or None

    def fetch_restrictions(self):
        """Fetch the speed, curfew and area limits set in the app."""
        if not self.restrictions_available:
            return
        resp = self._get(
            '{}v1/cars/{}/settings/gfc_restrictions'.format(self.session.settings['user_base_url'], self.vin),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        self.restrictions = {
            key: [item for item in (body.get(key) or []) if isinstance(item, dict)]
            for key in ('speedRestrictions', 'curfewRestrictions', 'areaRestrictions')
        }

    def set_restriction(self, kind, number, parameters, cyclic=None, enable=True):
        """Create a limit, or replace the one that has the same number.

        The rest of an existing limit is kept, such as its name.
        """
        path, key, highest = RESTRICTION_KINDS[kind]
        if not 1 <= number <= highest:
            raise ValueError(f"The number of a {kind} limit goes from 1 to {highest}")
        self.fetch_restrictions()
        if self.restrictions is None:
            raise ValueError("This car has no speed, curfew and area limits")
        current = self._restriction(kind, number) or {}
        now = datetime.datetime.now(datetime.timezone.utc)
        item = {
            'name': 'Home Assistant',
            'emoji': 'U+1F697',
            'popup': 'on',
            'cyclic': 'oneTimePerTrip',
            'startDate': now.strftime('%Y-%m-%dT%H:%M:%SZ'),
            # Like the app: ten years, without the 29th of February
            'endDate': (now + datetime.timedelta(days=3650)).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'id': number,
            'enable': enable,
            'parameters': parameters,
        }
        # Only the fields the app sends: Nissan lists more of them
        for name in ('name', 'emoji', 'popup', 'cyclic', 'startDate', 'endDate'):
            if current.get(name) is not None:
                item[name] = current[name]
        if cyclic is not None:
            item['cyclic'] = cyclic
        if kind == 'curfew':
            del item['startDate'], item['endDate']
        resp = self._post(
            '{}v1/cars/{}/settings/{}'.format(self.session.settings['user_base_url'], self.vin, path),
            data=json.dumps({key: [item]}),
            headers={'Content-Type': 'application/json'}
        )
        self._check_restriction_response(resp)
        return item

    def delete_restriction(self, kind, number):
        path = RESTRICTION_KINDS[kind][0]
        self.session.drop_idle_connections()
        resp = self._request(
            'DELETE',
            '{}v1/cars/{}/settings/{}/{}'.format(self.session.settings['user_base_url'], self.vin, path, number),
            headers={'Content-Type': 'application/json'},
            max_retries=1
        )
        self._check_restriction_response(resp)

    @staticmethod
    def _check_restriction_response(resp):
        try:
            body = resp.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get('errors'):
            raise ValueError(body['errors'])
        if not resp.ok:
            raise ValueError(f"Nissan answered with the status {resp.status_code}")

    def _restriction(self, kind, number):
        for item in (self.restrictions or {}).get(RESTRICTION_KINDS[kind][1], []):
            if str(item.get('id')) == str(number):
                return item
        return None

    def one_restriction_change(self):
        """A context in which no other change of the limits can start."""
        return self._restrictions_lock

    def wait_for_restriction(self, kind, number, expected=None, timeout=90, interval=5):
        """Whether Nissan lists the limit as expected, or no longer if None."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(interval)
            try:
                self.fetch_restrictions()
            except NissanAuthError:
                raise
            except (requests.RequestException, ValueError) as error:
                _LOGGER.debug("No limits for #%s: %s", self.vin[-3:], redact_vin(error, self.vin))
                continue
            item = self._restriction(kind, number)
            if expected is None:
                if item is None:
                    return True
            elif item is not None and item.get('enable') == expected['enable'] and all(
                    _same_value((item.get('parameters') or {}).get(name), value)
                    for name, value in expected['parameters'].items() if name in RESTRICTION_VALUES):
                return True
        return False

    def refresh_hvac_status(self):
        resp = self._post(
            '{}v1/cars/{}/actions/refresh-hvac-status'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {'type': 'RefreshHvacStatus'}
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def initiate_srp(self):
        (salt, verifier) = SRP.enroll(self.user_id, self.vin)
        resp = self._post(
            '{}v1/cars/{}/actions/srp-initiates'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                "data": {
                    "type": "SrpInitiates",
                    "attributes": {
                        "s": salt,
                        "i": self.user_id,
                        "v": verifier
                    }
                }
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def validate_srp(self):
        a = SRP.generate_a()
        resp = self._post(
            '{}v1/cars/{}/actions/srp-sets'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                "data": {
                    "type": "SrpSets",
                    "attributes": {
                        "i": self.user_id,
                        "a": a
                    }
                }
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    """
    Other vehicle controls to implement / investigate:
        DataReset
        DeleteCurfewRestrictions
        CreateCurfewRestrictions
        CreateSpeedRestrictions
        SrpInitiates
        DeleteAreaRestrictions
        SrpDelete
        SrpSets
        OpenClose
        EngineStart
        LockUnlock
        CreateAreaRestrictions
        DeleteSpeedRestrictions
    """

    def control_charging(self, action: str, srp: str=None):
        assert action in ('stop', 'start')
        if action == 'start' and Feature.CHARGING_START not in self.features:
            return
        if action == 'stop' and Feature.CHARGING_STOP not in self.features:
            return
        attributes = {
            'action': action,
        }
        if srp is not None:
            attributes['srp'] = srp
        resp = self._post(
            '{}v1/cars/{}/actions/charging-start'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {
                    'type': 'ChargingStart',
                    'attributes': attributes
                }
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def control_horn_lights(self, action: str, target: str, duration: int=5, srp: str=None):
        if Feature.HORN_AND_LIGHTS not in self.features:
            return
        assert target in ('horn_lights', 'lights', 'horn')
        assert action in ('stop', 'start', 'double_start')
        attributes = {
            'action': action,
            'duration': duration,
            'target': target,
        }
        if srp is not None:
            attributes['srp'] = srp
        resp = self._post(
            '{}v1/cars/{}/actions/horn-lights'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {
                    'type': 'HornLights',
                    'attributes': attributes
                }
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def set_hvac_status(self, action: HVACAction, target_temperature: int=21, start: datetime.datetime=None, srp: str=None):
        if Feature.CLIMATE_ON_OFF not in self.features:
            return

        if target_temperature < 16 or target_temperature > 26:
            raise ValueError('Temperature must be between 16 & 26 degrees')

        attributes = {
            'action': action.value
        }
        if action == HVACAction.START:
            attributes['targetTemperature'] = target_temperature
        if start is not None:
            attributes['startDateTime'] = start.isoformat(timespec='seconds')
        if srp is not None:
            attributes['srp'] = srp

        resp = self._post(
            '{}v1/cars/{}/actions/hvac-start'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {
                    'type': 'HvacStart',
                    'attributes': attributes
                }
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    @property
    def supports_remote_lock(self):
        """Whether the doors can be locked without the PIN of the app.

        The app asks for its PIN (an SRP proof) on the older platforms, which
        this does not implement. On CCS2 cars it sends the command without.
        """
        return self.ccs_generation == CCS2 and self._has_remote_lock_services

    def lock_unlock(self, action: str, group: LockableDoorGroup=LockableDoorGroup.DOORS_AND_HATCH):
        """Lock or unlock the car. Return the ID to follow the command with."""
        if action not in ('lock', 'unlock'):
            raise ValueError("The action must be lock or unlock")
        if not self.supports_remote_lock:
            raise ValueError("This car cannot be locked without the PIN of the app")
        resp = self._post(
            '{}v1/cars/{}/actions/lock-unlock'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {
                    'type': 'LockUnlock',
                    'attributes': {'action': action, 'target': group.value}
                }
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body.get('data', {}).get('id')

    def wait_for_action(self, action_id, timeout=60, interval=2):
        """Return the final status of a command and its error code.

        The status is None when there is no final answer in time: the car may
        have carried out the command or not.
        """
        deadline = time.monotonic() + timeout
        while action_id and time.monotonic() < deadline:
            time.sleep(interval)
            try:
                resp = self._request(
                    'GET',
                    '{}v1/cars/{}/actions/status'.format(self.session.settings['action_status_base_url'], self.vin),
                    params={'actionId': action_id},
                    headers={'Content-Type': 'application/vnd.api+json'},
                    max_retries=1
                )
                data = resp.json().get('data') or {}
            except NissanAuthError:
                raise
            except (requests.RequestException, ValueError) as error:
                _LOGGER.debug("No command status for #%s: %s", self.vin[-3:], redact_vin(error, self.vin))
                continue
            # Nothing is there in the first seconds: the service answers 404
            attributes = data.get('attributes') or data
            status = str(attributes.get('status') or '').upper()
            if status in FINAL_ACTION_STATUSES:
                return status, attributes.get('errorCode')
        return None, None

    def fetch_hvac_status(self):
        # The new Micra only lists CLIMATE_ON_OFF, not the two temperature
        # services, yet its hvac-status endpoint answers.
        if (Feature.INTERIOR_TEMP_SETTINGS not in self.features
                and Feature.TEMPERATURE not in self.features
                and Feature.CLIMATE_ON_OFF not in self.features):
            return
        
        resp = self._get(
            '{}v1/cars/{}/hvac-status'.format(self.session.settings['car_adapter_base_url'], self.vin),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        hvac_data = body['data']['attributes']
        self.external_temperature = hvac_data.get('externalTemperature')
        self.internal_temperature = hvac_data.get('internalTemperature')
        self.next_target_temperature = hvac_data.get('nextTargetTemperature')
        if 'hvacStatus' in hvac_data:
            self.hvac_status = hvac_data['hvacStatus'] == "on"
        if 'nextHvacStartDate' in hvac_data:
            self.next_hvac_start_date = datetime.datetime.fromisoformat(hvac_data['nextHvacStartDate'].replace('Z','+00:00'))
        if 'lastUpdateTime' in hvac_data:
            self.hvac_status_last_updated = datetime.datetime.fromisoformat(hvac_data['lastUpdateTime'].replace('Z','+00:00'))

    def refresh_battery_status(self):
        resp = self._post(
            '{}v1/cars/{}/actions/refresh-battery-status'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {'type': 'RefreshBatteryStatus'}
            }),
            headers={'Content-Type': 'application/vnd.api+json'}
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def _note_battery_status_error(self, errors):
        """Record an errored battery-status response.

        The endpoint is not EV-only - some ICE vehicles publish their range
        under it - so we probe rather than trusting the feature list. Stop once
        it has failed consistently, instead of re-requesting on every update.
        """
        self._battery_status_errors += 1
        if self._battery_status_errors >= BATTERY_STATUS_ERROR_LIMIT:
            _LOGGER.debug(
                "Vehicle #%s does not serve battery-status (%s); no longer requesting it",
                self.vin[-3:], errors)
            self._battery_status_supported = False

    @property
    def is_electric(self):
        """True for a battery electric car. An e-POWER is not one."""
        return self.ice_or_ev == "EV" or self.energy == "ELECTRIC"

    def _battery_versions(self):
        """The battery-status versions to try, the most likely one first.

        v1 can answer a recent electric car with zeros and no error, so
        falling back when it fails is not enough: those start from v3.
        """
        model = (self.model_name or "").upper()
        electric = Feature.BATTERY_STATUS in self.features
        if electric and model == "TOWNSTAR":
            versions = ["v2", "v3", "v1"]
        elif ((electric and self.can_generation == "C1A_HS EVO")
              or model in ("MICRA", "ARIYA")
              or (self.model_code or "").upper().startswith("ZE2")):
            versions = ["v3", "v2", "v1"]
        else:
            versions = ["v1", "v2", "v3"]
        if self._battery_version is not None:
            versions.remove(self._battery_version)
            versions.insert(0, self._battery_version)
        return versions

    def _get_battery_status(self, version):
        if version == "v3":
            url = "{}v3/cars/{}/battery-status".format(self.session.settings['user_base_url'], self.vin)
            if self.can_generation:
                url += "?canGen={}".format(self.can_generation)
        else:
            url = "{}{}/cars/{}/battery-status".format(
                self.session.settings['car_adapter_base_url'], version, self.vin)
        return self._get(url, headers={'Content-Type': 'application/vnd.api+json'})

    def fetch_battery_status(self):
        """Fetch the battery data from the version of the API this car serves.

        The endpoint isn't just for EV's. ICE Nissans publish the range under
        this! There is no obvious feature to qualify this, so we just suck it
        and see. Another version is tried only when one is not served here.
        """
        if not self._battery_status_supported:
            return

        for version in self._battery_versions():
            resp = self._get_battery_status(version)
            try:
                body = resp.json()
            except ValueError:
                if resp.status_code not in (404, 501):
                    raise
                body = {'errors': "HTTP {}".format(resp.status_code)}
            if not self._version_unavailable(resp, body):
                break

        if 'errors' in body:
            if self._battery_declared:
                raise ValueError(body['errors'])
            if self.is_electric:
                # Not listed by Nissan: do without it, but keep asking
                _LOGGER.debug("No battery data for #%s: %s", self.vin[-3:], body['errors'])
            else:
                self._note_battery_status_error(body['errors'])
            return

        if 'data' not in body or 'attributes' not in body['data']:
            return

        self._battery_status_errors = 0
        self._battery_version = version
        battery_data = body['data']['attributes']
        if version == "v1":
            self._parse_battery_v1(battery_data)
        else:
            self._parse_battery_v2(battery_data)

    def _parse_battery_v1(self, battery_data):
        self.battery_capacity = battery_data.get('batteryCapacity')  # kWh
        self.battery_level = battery_data.get('batteryLevel')  # %
        self.battery_temperature = battery_data.get('batteryTemperature')  # Fahrenheit?
        # same meaning as battery level, different scale. 240 = 100%
        self.battery_bar_level = battery_data.get('batteryBarLevel')
        self.instantaneous_power = battery_data.get('instantaneousPower')  # kW
        self.charging_speed = ChargingSpeed(battery_data.get('chargePower'))
        self.charge_time_required_to_full = {
            ChargingSpeed.FAST: battery_data.get('timeRequiredToFullFast'),
            ChargingSpeed.NORMAL: battery_data.get('timeRequiredToFullNormal'),
            ChargingSpeed.SLOW: battery_data.get('timeRequiredToFullSlow'),
            ChargingSpeed.ADAPTIVE: None
        }
        self.range_hvac_off = battery_data.get('rangeHvacOff')
        self.range_hvac_on = battery_data.get('rangeHvacOn')
        self._parse_battery_time('battery_status_last_updated', battery_data.get('lastUpdateTime'))

        # Everything below is EV-only
        if self.range_hvac_on is None and Feature.BATTERY_STATUS not in self.features:
            return

        self._parse_charge_status(battery_data)

    def _parse_battery_v2(self, battery_data):
        """Versions 2 and 3, served to the recent cars (Ariya, Micra EV,
        Townstar, Leaf 2026). Some names of the fields change between them."""
        def first(*keys):
            # 0 is a real value: a flat battery, or a finished charge
            return next((battery_data[k] for k in keys if battery_data.get(k) is not None), None)

        self.battery_level = first('batteryLevel', 'stateOfCharge')
        self.battery_capacity = battery_data.get('batteryCapacity')
        self.battery_temperature = battery_data.get('batteryTemperature')
        self.instantaneous_power = battery_data.get('instantaneousPower')
        self.range_hvac_off = None
        self.range_hvac_on = first('batteryAutonomy', 'rangeHvacOn')
        self.charging_speed = ChargingSpeed(None)
        self.charge_time_required_to_full = {
            ChargingSpeed.FAST: None,
            ChargingSpeed.NORMAL: None,
            ChargingSpeed.SLOW: None,
            ChargingSpeed.ADAPTIVE: battery_data.get('chargingRemainingTime')
        }
        self._parse_battery_time('battery_status_last_updated', first('lastUpdateTime', 'timestamp'))
        self._parse_charge_status(battery_data)

    def _parse_charge_status(self, battery_data):
        """Only 0 and 1 are clear. The Micra EV sends 0.3 both while it charges
        and while it does not (issue #187), so the rest is unknown."""
        charge = battery_data.get('chargingStatus')
        if charge is None:
            charge = battery_data.get('chargeStatus')
        self.charging_status_raw = charge
        self.plug_status_raw = battery_data.get('plugStatus')
        self.charging = self._known_status(ChargingStatus, charge)
        self.plugged_in = self._known_status(PluggedStatus, self.plug_status_raw)
        self._parse_battery_time('plugged_in_time', battery_data.get('vehiclePlugTimestamp'))
        self._parse_battery_time('unplugged_time', battery_data.get('vehicleUnplugTimestamp'))

    @staticmethod
    def _known_status(status, value):
        try:
            return status(value)
        except ValueError:
            if value is not None:
                _LOGGER.debug("Unknown %s: %s", status.__name__, value)
            return None

    def _parse_battery_time(self, attribute, value):
        """Keep the previous time if the new one is missing or not valid."""
        try:
            setattr(self, attribute, datetime.datetime.fromisoformat(value.replace('Z', '+00:00')))
        except (AttributeError, ValueError):
            pass

    def _read_charging(self, base_url, path):
        """Return what Nissan answers about the charging settings, or None.

        Only electric cars have them, and not all of them. A refusal is final
        until the next restart, so that a car without them is asked only once.
        """
        if Feature.BATTERY_STATUS not in self.features:
            return None
        if self.charging_reads.get(path, {}).get('refused'):
            return None
        resp = self._get(
            '{}v1/cars/{}/{}'.format(self.session.settings[base_url], self.vin, path),
            headers={'Content-Type': 'application/vnd.api+json'})
        try:
            body = resp.json()
        except ValueError:
            body = None
        # The gateway can also report an error with a 200: then only the code
        # in the body tells
        errors = body.get('errors') if isinstance(body, dict) else None
        codes = {str(resp.status_code)}
        if isinstance(errors, list):
            codes |= {str(e.get('code')) for e in errors if isinstance(e, dict)}
        if errors or resp.status_code >= 400 or not isinstance(body, dict):
            self.charging_reads[path] = {
                'status': resp.status_code,
                'refused': bool(codes & {'400', '403', '404', '405', '501'})}
            _LOGGER.debug("No %s for #%s: %s", path, self.vin[-3:], sorted(codes))
            return None
        # Some answers are wrapped in data and attributes, others are not
        data = body.get('data', body)
        if isinstance(data, dict):
            data = data.get('attributes', data)
        if not isinstance(data, dict):
            data = {}
        self.charging_reads[path] = {'status': resp.status_code, 'fields': _shape(data)}
        return data

    def fetch_charge_limit(self):
        """Fetch the level at which the car stops charging."""
        data = self._read_charging('user_base_url', 'minimum-charge-limit')
        if data is None:
            return
        limit = data.get('stopChargingTarget')
        # 0 would mean never charging: more likely no limit
        valid = isinstance(limit, (int, float)) and not isinstance(limit, bool) and 0 < limit <= 100
        self.charge_limit = limit if valid else None

    def fetch_charge_schedules(self):
        """Fetch the programmed charging times."""
        for path in CHARGE_SCHEDULE_PATHS:
            data = self._read_charging('car_adapter_base_url', path)
            if data is None:
                continue
            programs = data.get('programs')
            schedules = data.get('schedules')
            if isinstance(programs, list):
                self.charge_mode = data.get('chargeModeRq')
                self.charge_schedules = [
                    self._parse_program(p) for p in programs if isinstance(p, dict)]
                return
            if isinstance(schedules, list):
                self.charge_mode = data.get('mode')
                self.charge_schedules = [
                    self._parse_schedule(s) for s in schedules if isinstance(s, dict)]
                return

    @staticmethod
    def _parse_program(program):
        """A departure time for some days of the week. As Nissan sends it: the
        time zone is not known."""
        return {
            'active': program.get('programActivationStatus') is True,
            'type': program.get('programType'),
            'departure': program.get('programDepartureTime'),
            'days': [day for day in WEEKDAYS
                     if program.get('programActivation' + day.capitalize()) is True],
        }

    @staticmethod
    def _parse_schedule(schedule):
        """A start, in UTC ("T22:30Z"), and a duration for each day."""
        return {
            'active': schedule.get('activated') is True,
            'days': {
                day: {'start': schedule[day].get('startTime'), 'duration': schedule[day].get('duration')}
                for day in WEEKDAYS if isinstance(schedule.get(day), dict)},
        }

    def set_energy_unit_cost(self, cost):
        resp = self._post(
            '{}v1/cars/{}/energy-unit-cost'.format(self.session.settings['car_adapter_base_url'], self.vin),
            data=json.dumps({
                'data': {
                    'type': {}
                }
            })
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])

    def fetch_trip_histories(self, period: Period=None, start: datetime.date=None, end: datetime.date=None):
        if period is None:
            period = Period.DAILY
        if start is None and end is None and period == Period.MONTHLY:
            end = datetime.datetime.now(datetime.UTC).date()
            start = end.replace(day=1)
        elif start is None:
            start = datetime.datetime.now(datetime.UTC).date()
        if end is None:
            end = start
        resp = self._get(
            '{}v1/cars/{}/trip-history'.format(self.session.settings['car_adapter_base_url'], self.vin),
            params={
                'type': period.value,
                'start': start.isoformat(),
                'end': end.isoformat()
            }
        )
        if not 200 <= resp.status_code < 300:
            raise ValueError(f"Trip history request failed with HTTP {resp.status_code}")
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        summaries = body['data']['attributes']['summaries']
        if not isinstance(summaries, list):
            raise ValueError("Trip summaries must be a list")
        return [TripSummary(s, self.vin) for s in summaries]

    def fetch_trips(self, start: datetime.date, end: datetime.date):
        """Single trips, oldest first. Each has only its end and its distance.

        Nissan silently cuts the list one month after start.
        """
        resp = self._get(
            '{}v1/cars/{}/trips'.format(self.session.settings['car_adapter_base_url'], self.vin),
            params={'start': start.strftime('%Y%m%d'), 'end': end.strftime('%Y%m%d')}
        )
        if not 200 <= resp.status_code < 300:
            raise ValueError(f"Trips request failed with HTTP {resp.status_code}")
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        # Accept the list bare or wrapped, like other answers of this host
        journeys = (body.get('data') or {}).get('attributes', body)['journeys']
        if not isinstance(journeys, list):
            raise ValueError("Journeys must be a list")
        return sorted(
            ({
                'end': datetime.datetime.fromisoformat(j['endDate'].replace('Z', '+00:00')),
                'distance': j['distance'],  # km
            } for j in journeys),
            key=lambda trip: trip['end'],
        )

    def fetch_notifications(
            self,
            language: Language=None,
            category_key: NotificationCategoryKey=None,
            status: NotificationStatus=None,
            start: datetime.datetime=None,
            end: datetime.datetime=None,
            # offset
            from_: int=1,
            # limit
            to: int=20,
            order: Order=None
            ):

        if language is None:
            language = Language.EN
        params = {
            'realm': self.session.copy_realm,
            'langCode': language.value,
        }
        if category_key is not None:
            params['categoryKey'] = category_key.value
        if status is not None:
            params['status'] = status.value
        if start is not None:
            params['start'] = start.isoformat(timespec='seconds')
            if start.tzinfo is None:
                # Assume UTC
                params['start'] += 'Z'
        if end is not None:
            params['end'] = start.isoformat(timespec='seconds')
            if end.tzinfo is None:
                # Assume UTC
                params['end'] += 'Z'
        resp = self._get(
            '{}v2/notifications/users/{}/vehicles/{}'.format(self.session.settings['notifications_base_url'], self.user_id, self.vin),
            params=params
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return [Notification(m, language, self.vin) for m in body['data']['attributes']['messages']]

    def mark_notifications(self, messages: List[Notification]):
        """Take a list of notifications and set their status remotely
        to the one held locally (read / unread)."""

        resp = self._post(
            '{}v2/notifications/users/{}/vehicles/{}'.format(self.session.settings['notifications_base_url'], self.user_id, self.vin),
            data=json.dumps([
                {'notificationId': m.id, 'status': m.status.value}
                for m in messages
            ])
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return body

    def fetch_notification_settings(self, language: Language=None):
        if language is None:
            language = Language.EN
        params = {
            'langCode': language.value,
        }
        resp = self._get(
            '{}v1/rules/settings/users/{}/vehicles/{}'.format(self.session.settings['notifications_base_url'], self.user_id, self.vin),
            params=params
        )
        body = resp.json()
        if 'errors' in body:
            raise ValueError(body['errors'])
        return [
            NotificationRule(r, language, self.vin)
            for r in body['settings']
        ]

    def update_notification_settings(self):
        # TODO
        pass

    @staticmethod
    def _cockpit_payload(body):
        """Return data.attributes if this is a usable cockpit response."""
        if not isinstance(body, dict) or body.get('errors'):
            return None
        data = body.get('data')
        if isinstance(data, dict) and isinstance(data.get('attributes'), dict):
            return data['attributes']
        return None

    @staticmethod
    def _version_unavailable(response, body):
        """True if the response means this API version is not served here.

        Only 404 and 501 qualify. A 403 or a 500 is a real failure and must
        surface instead of sending us on to try another version.
        """
        if response.status_code in (404, 501):
            return True
        errors = body.get('errors') if isinstance(body, dict) else None
        if not isinstance(errors, list):
            return False
        return any(
            str(error.get('code')) in ('404', '501')
            for error in errors if isinstance(error, dict)
        )

    def _fetch_cockpit_attributes(self):
        """Fetch cockpit data, resolving which API version this car serves."""
        # Try the version we already know works, but keep the others as a
        # fallback in case the gateway starts serving a different one.
        candidates = [v for v in COCKPIT_VERSIONS if v != self._cockpit_version]
        if self._cockpit_version is not None:
            candidates.insert(0, self._cockpit_version)

        body = None
        for version in candidates:
            resp = self._get("{}{}/cars/{}/cockpit".format(
                self.session.settings['car_adapter_base_url'], version, self.vin))
            body = resp.json()

            attributes = self._cockpit_payload(body)
            if attributes is not None:
                if self._cockpit_version != version:
                    _LOGGER.debug("Using the %s cockpit endpoint for #%s",
                                  version, self.vin[-3:])
                    self._cockpit_version = version
                return attributes

            # Anything other than "this version is not served here" is a real
            # error, so stop rather than probing the remaining versions.
            if not self._version_unavailable(resp, body):
                break

        if isinstance(body, dict) and body.get('errors'):
            raise ValueError(body['errors'])
        raise ValueError(body)

    def fetch_warning_lamps(self):
        """Fetch the warning lamps of the instrument cluster from the health report.

        Served by the same host as the vehicle list. Each lamp is 0 (off) or
        1 (on). Negative numbers mean "absent" (-1) or "unknown" (-2) and are
        left out.
        """
        body = self._fetch_health_report('malfunctionIndicatorLamps')
        lamps = body.get('malfunctionIndicatorLamps')
        if isinstance(lamps, dict):
            self.warning_lamps = {k: v for k, v in lamps.items() if isinstance(v, (int, float)) and v >= 0}

    def fetch_cockpit(self):
        cockpit_data = self._fetch_cockpit_attributes()
        self.eco_score = cockpit_data.get('ecoScore')
        self.fuel_autonomy = cockpit_data.get('fuelAutonomy')
        self.fuel_consumption = cockpit_data.get('fuelConsumption')
        self.fuel_economy = cockpit_data.get('fuelEconomy')
        self.fuel_level = cockpit_data.get('fuelLevel')
        if 'fuelLowWarning' in cockpit_data:
            self.fuel_low_warning = bool(cockpit_data.get('fuelLowWarning', False))
        self.fuel_quantity = cockpit_data.get('fuelQuantity')  # litres
        if self.is_electric:
            # The recent electric cars report a tank, always at 0
            self.fuel_autonomy = self.fuel_level = self.fuel_quantity = None
        elif self.fuel_quantity == 0 and self.fuel_autonomy:
            # Some petrol cars answer 0 litres with fuel in the tank. A tank
            # that is really empty has no range left. From @jmrplens, #191.
            self.fuel_quantity = None
        self.mileage = cockpit_data.get('mileage')
        self.total_mileage = cockpit_data.get('totalMileage')
        self.due_mileage = cockpit_data.get('dueMileage')
        self.engine_oil_range = cockpit_data.get('engineOilDrainingRange')  # km
        # A car without the value sends 65534, and Nissan adds it to the
        # odometer to make the due mileage (Leaf 2026, issue 2 of the fork)
        if (self.engine_oil_range or 0) >= NO_DISTANCE:
            self.engine_oil_range = None
        if (None not in (self.due_mileage, self.total_mileage)
                and self.due_mileage - self.total_mileage >= NO_DISTANCE):
            self.due_mileage = None


class TripSummary:

    def __init__(self, data, vin):
        self.vin = vin
        self.trip_count = data['tripsNumber']
        self.total_distance = data['distance']  # km
        self.total_duration = data['duration']  # minutes
        self.first_trip_start = datetime.datetime.fromisoformat(data['firstTripStart'].replace('Z','+00:00'))
        self.last_trip_end = datetime.datetime.fromisoformat(data['lastTripEnd'].replace('Z','+00:00'))
        self.consumed_fuel = data['consumedFuel']  # litres
        self.consumed_electricity = data['consumedElectricity']  # W
        self.saved_electricity = data['savedElectricity']  # W
        if 'day' in data:
            self.start = self.end = datetime.date(int(data['day'][:4]), int(data['day'][4:6]), int(data['day'][6:]))
        elif 'month' in data:
            start_year = int(data['month'][:4])
            start_month = int(data['month'][4:])
            end_month = start_month + 1
            end_year = start_year
            if end_month > 12:
                end_month = 1
                end_year = end_year + 1
            self.start = datetime.date(start_year, start_month, 1)
            self.end = datetime.date(end_year, end_month, 1) - datetime.timedelta(days=1)
        elif 'year' in data:
            self.start = datetime.date(int(data['year']), 1, 1)
            self.end = datetime.date(int(data['year']) + 1, 1, 1) - datetime.timedelta(days=1)

    def __str__(self):
        return '{} trips covering {} kilometres over {} minutes using {} litres fuel and {} kilowatt-hours electricity'.format(
            self.trip_count, self.total_distance, self.total_duration, self.consumed_fuel, self.consumed_electricity
        )


class NotificationRule:

    def __init__(self, data, language, vin):
        self.vin = vin
        self.language = language
        self.key = NotificationRuleKey(data['ruleKey'])
        self.title = data['ruleTitle']
        self.description = data['ruleDescription']
        self.priority = NotificationPriority(data['priority'])
        self.status = NotificationRuleStatus(data['status'])
        self.channels = [
            NotificationChannelType(c['channelType'])
            for c in data['channels']
        ]
        self.category = NotificationCategory(NotificationCategoryKey(data['categoryKey']), data['categoryTitle'])
        self.notification_type = None
        if 'notificationKey' in data:
            self.notification_type = NotificationType(
                NotificationTypeKey(data['notificationKey']),
                data['notificationTitle'],
                data['notificationMessage'],
                self.category,
                )
    
    def __str__(self):
        return '{}: {} ({})'.format(
            self.title or self.key,
            self.status.value,
            ', '.join(c.value for c in self.channels)
        )


class SRP:

    @classmethod
    def enroll(cls, user_id, vin):
        salt, verifier = '0'*20, 'ABCDEFGH'*64
        # salt = 20 hex chars, verifier = 512 hex chars
        return (salt, verifier)

    @classmethod
    def generate_a(cls):
        # 512 hex chars
        return ''

    @classmethod
    def generate_proof(cls, salt, b, user_id, confirm_code, order):
        """Required for remote lock / unlock."""
        # order = '<VIN>/<PERMISSIONS>'
        # where PERMISSIONS is one of:
        # * "BCI/Block"
        # * "BCI/Unblock"
        # * "RC/Delayed"
        # * "RC/Start"
        # * "RC/Stop"
        # * "RES/DoubleStart"
        # * "RES/Start"
        # * "RES/Stop"
        # * "RHL/Start/HornOnly"
        # * "RHL/Start/HornLight"
        # * "RHL/Start/LightOnly"
        # * "RHL/Stop"
        # * "RLU/Lock"
        # * "RLU/Unlock"
        # * "RPC_ICE/Start"
        # * "RPC_ICE/Stop"
        # * "RPU_CCS/Disable"
        # * "RPU_CCS/Enable"
        # * "RPU_SVTB/Disable"
        # * "RPU_SVTB/Enable"
        pass
