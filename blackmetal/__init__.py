"""BLACKMETAL launcher: a desktop window that installs, updates, registers and starts the games."""
NAME = "BLACKMETAL"
VERSION = "0.2.0"
# The catalogue of released games. Override with BLACKMETAL_MANIFEST or --manifest.
# Tried in order; the first that answers wins. The repository's own file comes first: it is
# the one that is certain to exist and to move with the releases. The site copy is the mirror.
MANIFEST_URLS = (
    "https://raw.githubusercontent.com/blackmetaltech/launcher/main/games.json",
    "https://blackmetal.tech/launcher/games.json",
)
MANIFEST_URL = MANIFEST_URLS[0]
STOP_GRACE_S = 5
# The published catalogue is read at start-up (and by "Check for updates"); a start with no
# network keeps the last one it read.
CATALOGUE_LIVE = True
