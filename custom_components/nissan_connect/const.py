DOMAIN = "nissan_connect"
CONFIG_VERSION = 1
ENTITY_TYPES = ["binary_sensor", "sensor", "button", "climate", "device_tracker", "lock"]

CONF_REMOTE_LOCK = "remote_lock"
CONF_UNLOCK_CODE = "unlock_code"
CONF_PUSH = "push"

DATA_VEHICLES = "vehicles"
DATA_PUSH = "push_listener"
DATA_COORDINATOR_FETCH = "coordinator_fetch"
DATA_COORDINATOR_POLL = "coordinator_poll"
DATA_COORDINATOR_STATISTICS = "coordinator_statistics"

DEFAULT_INTERVAL_POLL = 0
DEFAULT_INTERVAL_CHARGING = 15
DEFAULT_INTERVAL_STATISTICS = 60

DEFAULT_INTERVAL_FETCH = 10

DEFAULT_REGION = "EU"
REGIONS = ["EU"]
