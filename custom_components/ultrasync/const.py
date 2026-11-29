"""Constants the Interlogix/Hills ComNav UltraSync Hub."""

DOMAIN = "ultrasync"

# Scan Time (in seconds)
DEFAULT_SCAN_INTERVAL = 1

DEFAULT_NAME = "UltraSync"

# Option to show the panel's own names (e.g. "Front Door") on sensors
# instead of their slot names (e.g. "Zone1State"). Off by default.
CONF_PANEL_NAMES = "panel_names"
DEFAULT_PANEL_NAMES = False

# Services
SERVICE_AWAY = "away"
SERVICE_STAY = "stay"
SERVICE_DISARM = "disarm"
SERVICE_BYPASS = "bypass"
SERVICE_UNBYPASS = "unbypass"
SERVICE_SWITCH = "switch"
SERVICE_PANIC = "panic"
SERVICE_MEDICAL = "medical"
SERVICE_FIRE = "fire"

# Index used for managing loaded sensors
SENSORS = "sensors"

DATA_COORDINATOR = "coordinator"
DATA_UNDO_UPDATE_LISTENER = "undo_update_listener"
SENSOR_UPDATE_LISTENER = "ultrasync_update_sensors"
