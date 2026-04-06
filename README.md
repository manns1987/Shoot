# 🎮 PAC-MAN LAN DEATHMATCH

A real-time multiplayer LAN game — Pac-Men vs Ghosts deathmatch.  
One Python server hosts everything. All players connect via browser — no installs needed on player machines.

---

## Requirements (host machine only)

- Python 3.9+
- `websockets` library

---

## Installation

### Step 1 — Install Python
Download from https://python.org and install.  
✅ During install, check **"Add Python to PATH"**

### Step 2 — Install the websockets library
Open **Command Prompt** and run:
```
pip install websockets
```

### Step 3 — Find your local IP
Open Command Prompt and run:
```
ipconfig
```
Look for **IPv4 Address** under your active network adapter.  
Example: `192.168.1.105`

---

## Running the Game

### Step 1 — Start the server
Open Command Prompt in the game folder and run:
```
python server.py
```
You'll see output like:
```
============================================================
  🎮  PAC-MAN LAN DEATHMATCH  —  Server Ready
============================================================
  Your IP        : 192.168.1.105
  Game URL       : http://192.168.1.105:8766
  WebSocket Port : 8765
============================================================
```

### Step 2 — Share the Game URL
Send the **Game URL** to all players on your LAN.  
Everyone opens it in **Chrome or Edge** on their own machine.

### Step 3 — Players join
Each player:
1. Enters their name
2. Picks a role — **Pac-Man 😀** or **Ghost 👻**
3. Waits in the lobby

### Step 4 — Admin starts the game
Click the **🔒 button** (bottom-right corner).  
Enter the admin password (default: `admin123`).  
Click **▶ FORCE START**.

---

## Controls

| Key | Action |
|-----|--------|
| `W` / `↑` | Move Up |
| `S` / `↓` | Move Down |
| `A` / `←` | Move Left |
| `D` / `→` | Move Right |

---

## Configuration

Edit `config.py` to change game settings:

```python
GAME_TIMER        = 180     # Match duration in seconds
PAC_LIVES         = 3       # Lives per Pac-Man
PAC_RESPAWN_TIME  = 5       # Seconds before Pac-Man respawns
MIN_PLAYERS       = 2       # Minimum players to start
POWER_DURATION    = 8       # Seconds powered-up pellet lasts
MAP_SIZE          = "large" # Options: "medium", "large", "xlarge"
ADMIN_PASSWORD    = "admin123"
```

Restart the server after changing config.

---

## Game Rules

**Objective**
- **Pac-Men** — survive until the timer runs out
- **Ghosts** — eliminate all Pac-Men before time runs out

**Power Pellets** (⭐ glowing yellow dots)
- Pac-Man eats a power pellet → temporarily turns **green** and can eat ghosts
- Eaten ghost → becomes **spectator** for the rest of the round

**Lives**
- Pac-Man starts with configurable lives (default 3)
- Hit by ghost → lose 1 life, respawn after configurable delay
- All lives lost → spectator mode

**Win Conditions**
- All Pac-Men eliminated → **Ghosts Win**
- All Ghosts eliminated → **Pac-Men Win**
- Timer ends → team with more alive players wins (majority)
- Equal alive players at timer end → **Draw**

---

## Admin Panel

Click 🔒 button (bottom-right) anytime during lobby or game.

| Action | Description |
|--------|-------------|
| **Force Start** | Start game with current players |
| **Reset Game** | End game, clear all players, everyone re-registers |
| **Kick Player** | Remove a specific player |

---

## IP Persistence

- Each player is mapped by their **IP address**
- Refreshing or reopening the browser on the same machine restores their name and role automatically
- **Reset Game** clears all IP mappings — everyone must re-enter their name and pick a role

---

## Firewall Note (Windows)

If players can't connect, allow Python through Windows Firewall:
1. Open **Windows Defender Firewall**
2. Click **Allow an app through firewall**
3. Find **Python** and check both **Private** and **Public**

Or temporarily disable the firewall for testing.

---

## Ports Used

| Port | Purpose |
|------|---------|
| 8765 | WebSocket (game data) |
| 8766 | HTTP (serves the game page) |

Both must be accessible on your local network.
