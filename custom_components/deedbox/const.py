"""Constants for the Deedbox integration."""

from datetime import timedelta
import logging

DOMAIN = "deedbox"
LOGGER = logging.getLogger(__package__)

# Where Deedbox lives. Never save this in a config entry: read from here, a release that
# changes it moves every household that updates, with nothing to enter.
BASE_URL = "https://getdeedbox.com"
INTEGRATIONS_URL = f"{BASE_URL}/settings/integrations"
PRIVACY_URL = f"{BASE_URL}/privacy"
UPDATE_INTERVAL = timedelta(minutes=15)
ANALYTICS_INTERVAL = timedelta(days=1)

CONF_ANALYTICS = "analytics"
CONF_ANALYTICS_ID = "analytics_id"

ATTR_AMOUNT = "amount"
SERVICE_RECORD_USAGE = "record_usage"

# Starts the key of a usage-based task's sensor, before the task's id.
USAGE_KEY = "usage_"

# The same for a home's sensors, before the home's id.
VALUE_KEY = "estimated_value_"
BASIS_KEY = "adjusted_basis_"

# Deedbox covers homes in the US.
CURRENCY = "USD"
