"""BLACKMETAL launcher: a desktop window that installs, updates, registers and starts the games."""
NAME = "BLACKMETAL"
VERSION = "0.1.0"
# The catalogue of released games. Override with BLACKMETAL_MANIFEST or --manifest.
MANIFEST_URL = "https://blackmetal.tech/launcher/games.json"
STOP_GRACE_S = 5
# The check for the published catalogue stays off at start-up until that address is live, so no
# player sees "Catalogue not reached" on every start. "Check for updates" still asks; so does a
# catalogue named with BLACKMETAL_MANIFEST or --manifest.
CATALOGUE_LIVE = False
