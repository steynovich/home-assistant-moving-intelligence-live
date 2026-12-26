"""Constants for the Moving Intelligence Live integration."""

from datetime import timedelta

DOMAIN = "moving_intelligence_live"

# Options: {CONF_VOLTAGE: {"<vehicle id>": {CONF_ENABLED: bool, CONF_INTERVAL: minutes}}}
CONF_VOLTAGE = "voltage"
# {CONF_SHOW_ADDRESS: {"<vehicle id>": bool}}
CONF_SHOW_ADDRESS = "show_address"
# {CONF_SHOW_LICENSE_PLATE: {"<vehicle id>": bool}}
CONF_SHOW_LICENSE_PLATE = "show_license_plate"
CONF_ENABLED = "enabled"
CONF_INTERVAL = "interval"
CONF_VEHICLE = "vehicle"

DEFAULT_VOLTAGE_INTERVAL = 60
MIN_VOLTAGE_INTERVAL = 1
MAX_VOLTAGE_INTERVAL = 24 * 60

VEHICLE_UPDATE_INTERVAL = timedelta(hours=1)
# At this voltage or lower, periodic readings pause.
LOW_BATTERY_VOLTAGE = 12.0
# Live entities keep their last value this long after losing the connection.
CONNECTION_GRACE_PERIOD = timedelta(seconds=60)

KEY_ADDRESS = "address"
KEY_LICENSE_PLATE = "license_plate"
KEY_MILEAGE = "mileage"
KEY_BATTERY_VOLTAGE = "battery_voltage"
KEY_READ_BATTERY_VOLTAGE = "read_battery_voltage"
KEY_BATTERY_HEALTH = "battery_health"
