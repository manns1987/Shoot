# ============================================================
#  PAC-MAN LAN DEATHMATCH  —  Configuration
# ============================================================

# Server
HOST = "0.0.0.0"
PORT = 8765

# Game Rules
GAME_TIMER        = 180   # seconds — total match duration
PAC_LIVES         = 3     # lives each Pac-Man starts with
PAC_RESPAWN_TIME  = 5     # seconds before Pac-Man respawns after losing a life
MIN_PLAYERS       = 2     # minimum total players to allow game start (need ≥1 each side)

# Power Pellet
POWER_DURATION    = 8     # seconds Pac-Man stays powered up after eating a pellet

# Map
# Options: "medium", "large", "xlarge"
MAP_SIZE          = "large"

# Admin
ADMIN_PASSWORD    = "admin123"

# Tick rate
TICK_RATE         = 30    # server game-loop ticks per second
MOVE_RATE         = 8     # tile steps per second for player movement
LATE_JOIN_INVULN  = 3     # seconds of spawn protection for players joining mid-match
