"""
PAC-MAN LAN DEATHMATCH — WebSocket Game Server
Run: python server.py
Players connect via browser: http://<your-ip>:8765
"""

import asyncio
import json
import time
import random
import math
import logging
from collections import defaultdict
import websockets
from websockets.exceptions import ConnectionClosed
import config

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

# ──────────────────────────────────────────────
#  MAP DEFINITIONS
# ──────────────────────────────────────────────
TILE_EMPTY  = 0
TILE_WALL   = 1
TILE_POWER  = 2   # power pellet

MAP_CONFIGS = {
    "medium": (31, 21),
    "large":  (51, 31),
    "xlarge": (71, 41),
}

def generate_map(size_key):
    cols, rows = MAP_CONFIGS.get(size_key, MAP_CONFIGS["large"])
    grid = [[TILE_WALL] * cols for _ in range(rows)]

    def carve(r, c):
        dirs = [(0,2),(0,-2),(2,0),(-2,0)]
        random.shuffle(dirs)
        for dr, dc in dirs:
            nr, nc = r+dr, c+dc
            if 1 <= nr < rows-1 and 1 <= nc < cols-1 and grid[nr][nc] == TILE_WALL:
                grid[r+dr//2][c+dc//2] = TILE_EMPTY
                grid[nr][nc] = TILE_EMPTY
                carve(nr, nc)

    # Start carving from (1,1)
    grid[1][1] = TILE_EMPTY
    carve(1, 1)

    # Widen corridors — punch extra holes for a more open feel
    for _ in range((rows * cols) // 8):
        r = random.randint(1, rows-2)
        c = random.randint(1, cols-2)
        grid[r][c] = TILE_EMPTY

    # Border walls always solid
    for r in range(rows):
        grid[r][0] = grid[r][cols-1] = TILE_WALL
    for c in range(cols):
        grid[0][c] = grid[rows-1][c] = TILE_WALL

    # Place power pellets — one every ~40 empty cells
    empty_cells = [(r,c) for r in range(rows) for c in range(cols) if grid[r][c] == TILE_EMPTY]
    num_pellets = max(4, len(empty_cells) // 40)
    pellet_cells = random.sample(empty_cells, min(num_pellets, len(empty_cells)))
    for r, c in pellet_cells:
        grid[r][c] = TILE_POWER

    return grid, cols, rows

def get_spawn_points(grid, rows, cols, count, prefer_corners=False):
    candidates = [(r, c) for r in range(rows) for c in range(cols)
                  if grid[r][c] in (TILE_EMPTY, TILE_POWER)]
    if prefer_corners:
        candidates.sort(key=lambda p: min(p[0], rows-p[0]) + min(p[1], cols-p[1]))
        candidates = candidates[:max(count*4, 20)]
    else:
        random.shuffle(candidates)
    chosen = []
    for p in candidates:
        if all(abs(p[0]-q[0]) + abs(p[1]-q[1]) > 4 for q in chosen):
            chosen.append(p)
        if len(chosen) >= count:
            break
    while len(chosen) < count:
        chosen.append(random.choice(candidates))
    return chosen

def pick_join_spawn(grid, rows, cols, role, players):
    candidates = [(r, c) for r in range(rows) for c in range(cols)
                  if grid[r][c] in (TILE_EMPTY, TILE_POWER)]
    if not candidates:
        return (1, 1)

    if role == "ghost":
        candidates.sort(key=lambda p: min(p[0], rows-p[0]-1) + min(p[1], cols-p[1]-1))
    else:
        random.shuffle(candidates)

    occupied = {
        (p["r"], p["c"])
        for p in players
        if p.get("status") == "alive"
    }
    enemies = [p for p in players if p["role"] != role and p.get("status") == "alive"]
    allies = [p for p in players if p["role"] == role and p.get("status") == "alive"]

    best = None
    best_score = None
    for cell in candidates:
        if cell in occupied:
            continue
        enemy_dist = min((abs(cell[0]-p["r"]) + abs(cell[1]-p["c"]) for p in enemies), default=rows + cols)
        ally_dist = min((abs(cell[0]-p["r"]) + abs(cell[1]-p["c"]) for p in allies), default=rows + cols)
        wall_bias = min(cell[0], rows-cell[0]-1) + min(cell[1], cols-cell[1]-1)
        score = (
            enemy_dist,
            ally_dist if role == "pacman" else -wall_bias,
            random.random(),
        )
        if best_score is None or score > best_score:
            best_score = score
            best = cell

    return best or random.choice(candidates)

# ──────────────────────────────────────────────
#  GAME STATE
# ──────────────────────────────────────────────
class GameState:
    LOBBY    = "lobby"
    PLAYING  = "playing"
    ENDED    = "ended"

    def __init__(self):
        self.phase        = self.LOBBY
        self.ip_map       = {}          # ip -> {name, role, ws_id}
        self.players      = {}          # ws_id -> player dict
        self.connections  = {}          # ws_id -> websocket
        self.grid         = []
        self.cols         = 0
        self.rows         = 0
        self.timer_start  = 0
        self.power_pellets = set()      # (r,c) remaining
        self._lock        = asyncio.Lock()
        self._ws_counter  = 0

    def new_ws_id(self):
        self._ws_counter += 1
        return f"ws{self._ws_counter}"

    def reset(self):
        self.phase       = self.LOBBY
        self.ip_map      = {}
        self.players     = {}
        # keep connections alive — they'll get the reset broadcast
        self.grid        = []
        self.power_pellets = set()
        log.info("Game reset — all IP mappings cleared")

    def build_map(self):
        self.grid, self.cols, self.rows = generate_map(config.MAP_SIZE)
        self.power_pellets = {
            (r, c)
            for r in range(self.rows)
            for c in range(self.cols)
            if self.grid[r][c] == TILE_POWER
        }

    def serialise_grid(self):
        return self.grid  # list of lists

    def player_list(self):
        now = time.time()
        return [
            {
                **{k: v for k, v in p.items() if k != "ws"},
                "invulnerable": now < p.get("invulnerable_until", 0),
            }
            for p in self.players.values()
        ]

    def lobby_status(self):
        pacs    = [p for p in self.players.values() if p["role"] == "pacman" and p["connected"]]
        ghosts  = [p for p in self.players.values() if p["role"] == "ghost"  and p["connected"]]
        can_start = len(pacs) >= 1 and len(ghosts) >= 1 and len(pacs)+len(ghosts) >= config.MIN_PLAYERS
        return {"pacmen": len(pacs), "ghosts": len(ghosts), "can_start": can_start}

    def alive_counts(self):
        pacs   = sum(1 for p in self.players.values() if p["role"]=="pacman" and p["status"]=="alive")
        ghosts = sum(1 for p in self.players.values() if p["role"]=="ghost"  and p["status"]=="alive")
        return pacs, ghosts

    def time_left(self):
        if self.phase != self.PLAYING:
            return config.GAME_TIMER
        elapsed = time.time() - self.timer_start
        return max(0, config.GAME_TIMER - elapsed)

    def is_wall(self, r, c):
        if r < 0 or r >= self.rows or c < 0 or c >= self.cols:
            return True
        return self.grid[r][c] == TILE_WALL

    def can_step(self, r, c, dx, dy):
        if dx == 0 and dy == 0:
            return False
        return not self.is_wall(r + dy, c + dx)

    def place_player(self, p, r, c):
        p["r"] = r
        p["c"] = c
        p["x"] = float(c)
        p["y"] = float(r)

    def choose_direction(self, p):
        qdx, qdy = p.get("queued_dx", 0), p.get("queued_dy", 0)
        cdx, cdy = p.get("dx", 0), p.get("dy", 0)
        at_center = abs(p["x"] - p["c"]) <= POSITION_EPS and abs(p["y"] - p["r"]) <= POSITION_EPS

        if not at_center:
            if self.can_step(p["r"], p["c"], cdx, cdy):
                return
            p["dx"] = p["dy"] = 0
            return

        if self.can_step(p["r"], p["c"], qdx, qdy):
            p["dx"], p["dy"] = qdx, qdy
            p["queued_dx"] = p["queued_dy"] = 0
            return

        if self.can_step(p["r"], p["c"], cdx, cdy):
            return

        p["dx"] = p["dy"] = 0

    def advance_player(self, p, dt):
        remaining = config.MOVE_RATE * dt
        steps = 0

        while remaining > POSITION_EPS and steps < MAX_ADVANCE_STEPS:
            steps += 1
            self.choose_direction(p)
            dx, dy = p.get("dx", 0), p.get("dy", 0)
            if dx == 0 and dy == 0:
                break

            target_c = p["c"] + dx
            target_r = p["r"] + dy
            target_x = float(target_c)
            target_y = float(target_r)
            segment_remaining = math.hypot(target_x - p["x"], target_y - p["y"])

            if segment_remaining <= POSITION_EPS:
                self.place_player(p, target_r, target_c)
                continue

            travel = min(remaining, segment_remaining)
            p["x"] += dx * travel
            p["y"] += dy * travel
            remaining -= travel

            if segment_remaining - travel <= POSITION_EPS:
                self.place_player(p, target_r, target_c)


    def start_game(self):
        self.build_map()
        active = [p for p in self.players.values() if p["connected"]]
        pacs   = [p for p in active if p["role"] == "pacman"]
        ghosts = [p for p in active if p["role"] == "ghost"]

        pac_spawns   = get_spawn_points(self.grid, self.rows, self.cols, len(pacs), prefer_corners=False)
        ghost_spawns = get_spawn_points(self.grid, self.rows, self.cols, len(ghosts), prefer_corners=True)

        for i, p in enumerate(pacs):
            r, c = pac_spawns[i]
            p.update({"lives": config.PAC_LIVES, "status": "alive",
                       "powered": False, "power_end": 0, "score": 0,
                       "spawn_r": r, "spawn_c": c, "respawn_at": 0, "dx": 0, "dy": 0,
                       "queued_dx": 0, "queued_dy": 0, "next_move_at": 0, "invulnerable_until": 0})
            self.place_player(p, r, c)
        for i, p in enumerate(ghosts):
            r, c = ghost_spawns[i]
            p.update({"status": "alive", "score": 0,
                       "spawn_r": r, "spawn_c": c, "respawn_at": 0, "dx": 0, "dy": 0,
                       "queued_dx": 0, "queued_dy": 0, "next_move_at": 0, "invulnerable_until": 0})
            self.place_player(p, r, c)

        # mark spectators
        for p in self.players.values():
            if not p["connected"]:
                p["status"] = "spectator"

        self.phase       = self.PLAYING
        self.timer_start = time.time()
        log.info(f"Game started — {len(pacs)} pacmen vs {len(ghosts)} ghosts")

    def add_late_joiner(self, ws_id):
        p = self.players[ws_id]
        r, c = pick_join_spawn(self.grid, self.rows, self.cols, p["role"], list(self.players.values()))
        now = time.time()
        p.update({
            "status": "alive",
            "lives": config.PAC_LIVES if p["role"] == "pacman" else 0,
            "powered": False,
            "power_end": 0,
            "spawn_r": r,
            "spawn_c": c,
            "respawn_at": 0,
            "dx": 0,
            "dy": 0,
            "queued_dx": 0,
            "queued_dy": 0,
            "next_move_at": now,
            "invulnerable_until": now + config.LATE_JOIN_INVULN,
        })
        self.place_player(p, r, c)
        return p

    def respawn_pacman(self, ws_id, now):
        p = self.players[ws_id]
        rr, rc = pick_join_spawn(self.grid, self.rows, self.cols, "pacman", list(self.players.values()))
        p["status"] = "alive"
        p["spawn_r"] = rr
        p["spawn_c"] = rc
        p["respawn_at"] = 0
        p["dx"] = p["dy"] = 0
        p["queued_dx"] = p["queued_dy"] = 0
        p["next_move_at"] = now
        p["invulnerable_until"] = 0
        self.place_player(p, rr, rc)
        return p

GS = GameState()

# ──────────────────────────────────────────────
#  BROADCAST HELPERS
# ──────────────────────────────────────────────
async def send(ws, msg):
    try:
        await ws.send(json.dumps(msg))
    except Exception:
        pass

async def broadcast(msg, exclude=None):
    targets = [ws for wid, ws in GS.connections.items() if wid != exclude]
    if targets:
        data = json.dumps(msg)
        await asyncio.gather(*[ws.send(data) for ws in targets], return_exceptions=True)

async def broadcast_all(msg):
    await broadcast(msg, exclude=None)

async def broadcast_game_state():
    snap = {
        "type":    "game_tick",
        "players": GS.player_list(),
        "pellets": list(GS.power_pellets),
        "timer":   round(GS.time_left(), 1),
    }
    await broadcast_all(snap)

# ──────────────────────────────────────────────
#  MOVEMENT & COLLISION
# ──────────────────────────────────────────────
MOVE_INTERVAL = 1.0 / config.TICK_RATE  # seconds between moves
POSITION_EPS = 1e-4
COLLISION_RADIUS = 0.45
MAX_ADVANCE_STEPS = 12

def dist(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])

async def game_loop():
    next_tick = time.perf_counter()
    last_step = next_tick
    while True:
        if GS.phase != GameState.PLAYING:
            next_tick = time.perf_counter() + MOVE_INTERVAL
            last_step = next_tick
            await asyncio.sleep(0.05)
            continue

        now_perf = time.perf_counter()
        sleep_for = next_tick - now_perf
        if sleep_for > 0:
            await asyncio.sleep(sleep_for)
            now_perf = time.perf_counter()
        else:
            next_tick = now_perf

        next_tick += MOVE_INTERVAL
        now = time.time()
        dt = max(0.0, min(MOVE_INTERVAL * 2, now_perf - last_step))
        last_step = now_perf

        async with GS._lock:
            # Check timer
            if GS.time_left() <= 0:
                await end_game("timer")
                continue

            for p in GS.players.values():
                if p["status"] != "alive":
                    # check respawn
                    if p["role"] == "pacman" and p.get("respawn_at", 0) > 0:
                        if now >= p["respawn_at"]:
                            GS.respawn_pacman(p["ws_id"], now)
                    continue

                GS.advance_player(p, dt)

                # Power-up expiry
                if p["role"] == "pacman" and p.get("powered") and now > p.get("power_end", 0):
                    p["powered"] = False

                # Power pellet pickup
                if p["role"] == "pacman":
                    cell = (p["r"], p["c"])
                    if cell in GS.power_pellets and abs(p["x"] - p["c"]) <= 0.2 and abs(p["y"] - p["r"]) <= 0.2:
                        GS.power_pellets.discard(cell)
                        p["powered"]   = True
                        p["power_end"] = now + config.POWER_DURATION
                        p["score"]    += 50

            # Collision detection
            pacs   = [p for p in GS.players.values() if p["role"]=="pacman"  and p["status"]=="alive"]
            ghosts = [p for p in GS.players.values() if p["role"]=="ghost"   and p["status"]=="alive"]

            for pac in pacs:
                for ghost in ghosts:
                    if dist(pac, ghost) <= COLLISION_RADIUS:
                        if now < pac.get("invulnerable_until", 0) or now < ghost.get("invulnerable_until", 0):
                            continue
                        if pac.get("powered"):
                            # Pac eats ghost
                            ghost["status"]    = "spectator"
                            pac["score"]      += 200
                            await broadcast_all({"type": "event", "event": "ghost_eaten",
                                                  "victim": ghost["name"], "by": pac["name"]})
                        else:
                            # Ghost kills Pac
                            pac["lives"] -= 1
                            ghost["score"] += 100
                            if pac["lives"] <= 0:
                                pac["status"] = "spectator"
                                await broadcast_all({"type": "event", "event": "pac_eliminated",
                                                      "victim": pac["name"], "by": ghost["name"]})
                            else:
                                pac["status"]     = "respawning"
                                pac["respawn_at"] = now + config.PAC_RESPAWN_TIME
                                await broadcast_all({"type": "event", "event": "pac_hit",
                                                      "victim": pac["name"], "by": ghost["name"],
                                                      "lives": pac["lives"]})

            # Check instant win conditions
            alive_pacs, alive_ghosts = GS.alive_counts()
            if alive_pacs == 0:
                await end_game("ghosts_win_elimination")
            elif alive_ghosts == 0:
                await end_game("pacmen_win_elimination")
            else:
                await broadcast_game_state()

async def end_game(reason):
    GS.phase = GameState.ENDED
    alive_pacs, alive_ghosts = GS.alive_counts()

    if reason == "timer":
        if alive_pacs > alive_ghosts:
            winner = "pacmen"
        elif alive_ghosts > alive_pacs:
            winner = "ghosts"
        else:
            winner = "draw"
    elif reason == "ghosts_win_elimination":
        winner = "ghosts"
    else:
        winner = "pacmen"

    msg = {
        "type":       "game_over",
        "winner":     winner,
        "reason":     reason,
        "players":    GS.player_list(),
        "alive_pacs": alive_pacs,
        "alive_ghosts": alive_ghosts,
    }
    await broadcast_all(msg)
    log.info(f"Game over — {winner} wins ({reason})")

# ──────────────────────────────────────────────
#  MESSAGE HANDLERS
# ──────────────────────────────────────────────
async def handle_register(ws, ws_id, ip, data):
    name = data.get("name", "").strip()[:20]
    role = data.get("role", "")
    if not name or role not in ("pacman", "ghost"):
        await send(ws, {"type": "error", "msg": "Invalid name or role"})
        return

    async with GS._lock:
        # Remove old ws_id for this IP if any
        old_id = GS.ip_map.get(ip, {}).get("ws_id")
        if old_id and old_id in GS.players:
            GS.players[old_id]["connected"] = False

        GS.ip_map[ip] = {"name": name, "role": role, "ws_id": ws_id}
        GS.players[ws_id] = {
            "ws_id": ws_id, "name": name, "role": role,
            "connected": True, "status": "lobby",
            "r": 0, "c": 0, "x": 0.0, "y": 0.0, "lives": config.PAC_LIVES if role=="pacman" else 0,
            "powered": False, "power_end": 0, "score": 0,
            "spawn_r": 0, "spawn_c": 0, "respawn_at": 0,
            "dx": 0, "dy": 0, "queued_dx": 0, "queued_dy": 0, "next_move_at": 0, "invulnerable_until": 0,
        }
        if GS.phase == GameState.PLAYING:
            GS.add_late_joiner(ws_id)
            payload = {
                "type": "registered",
                "ws_id": ws_id,
                "name": name,
                "role": role,
                "phase": GS.phase,
                "pac_lives": config.PAC_LIVES,
                "game_timer": config.GAME_TIMER,
                "power_duration": config.POWER_DURATION,
                "move_rate": config.MOVE_RATE,
                "tick_rate": config.TICK_RATE,
                "grid": GS.serialise_grid(),
                "cols": GS.cols,
                "rows": GS.rows,
                "players": GS.player_list(),
                "pellets": list(GS.power_pellets),
                "timer": round(GS.time_left(), 1),
            }
        else:
            payload = {
                "type": "registered",
                "ws_id": ws_id,
                "name": name,
                "role": role,
                "pac_lives": config.PAC_LIVES,
                "game_timer": config.GAME_TIMER,
                "power_duration": config.POWER_DURATION,
                "move_rate": config.MOVE_RATE,
                "tick_rate": config.TICK_RATE,
            }

    await send(ws, payload)

    if GS.phase == GameState.PLAYING:
        await broadcast_all({
            "type": "event",
            "event": "late_join",
            "player": name,
            "role": role,
            "shield": config.LATE_JOIN_INVULN,
        })
        await broadcast_game_state()
        log.info(f"Late join: {name} entered active match as {role} from {ip}")
    else:
        await broadcast_all({"type": "lobby_update", "lobby": GS.lobby_status(), "players": GS.player_list()})
        log.info(f"Registered {name} as {role} from {ip}")

async def handle_move(ws, ws_id, data):
    if GS.phase != GameState.PLAYING:
        return
    p = GS.players.get(ws_id)
    if not p or p["status"] != "alive":
        return
    dx = data.get("dx", 0)
    dy = data.get("dy", 0)
    async with GS._lock:
        p["queued_dx"] = dx
        p["queued_dy"] = dy

async def handle_admin(ws, ws_id, data):
    action = data.get("action")
    pwd    = data.get("password", "")

    if pwd != config.ADMIN_PASSWORD:
        await send(ws, {"type": "admin_response", "ok": False, "msg": "Wrong password"})
        return

    if action == "start":
        async with GS._lock:
            lobby = GS.lobby_status()
            if not lobby["can_start"]:
                await send(ws, {"type": "admin_response", "ok": False,
                                 "msg": f"Need ≥1 Pac-Man and ≥1 Ghost (min {config.MIN_PLAYERS} total)"})
                return
            GS.start_game()
        await send(ws, {"type": "admin_response", "ok": True, "msg": "Game started!"})
        await broadcast_all({
            "type": "game_starting",
            "grid": GS.serialise_grid(),
            "cols": GS.cols, "rows": GS.rows,
            "players": GS.player_list(),
            "pellets": list(GS.power_pellets),
            "timer": config.GAME_TIMER,
            "move_rate": config.MOVE_RATE,
            "tick_rate": config.TICK_RATE,
        })
        log.info("Admin force-started game")

    elif action == "restart":
        async with GS._lock:
            lobby = GS.lobby_status()
            if not lobby["can_start"]:
                await send(ws, {"type": "admin_response", "ok": False,
                                 "msg": f"Need â‰¥1 Pac-Man and â‰¥1 Ghost (min {config.MIN_PLAYERS} total)"})
                return
            GS.start_game()
        await send(ws, {"type": "admin_response", "ok": True, "msg": "Match restarted!"})
        await broadcast_all({
            "type": "game_starting",
            "grid": GS.serialise_grid(),
            "cols": GS.cols, "rows": GS.rows,
            "players": GS.player_list(),
            "pellets": list(GS.power_pellets),
            "timer": config.GAME_TIMER,
            "move_rate": config.MOVE_RATE,
            "tick_rate": config.TICK_RATE,
        })
        log.info("Admin restarted match")

    elif action == "reset":
        async with GS._lock:
            GS.reset()
        await send(ws, {"type": "admin_response", "ok": True, "msg": "Game reset!"})
        await broadcast_all({"type": "game_reset"})
        log.info("Admin reset game")

    elif action == "kick":
        target_name = data.get("target", "")
        async with GS._lock:
            victim = next((p for p in GS.players.values() if p["name"] == target_name), None)
            if victim:
                victim_ws = GS.connections.get(victim["ws_id"])
                if victim_ws:
                    await send(victim_ws, {"type": "kicked"})
                del GS.players[victim["ws_id"]]
                GS.ip_map = {ip: v for ip, v in GS.ip_map.items() if v["name"] != target_name}
        await send(ws, {"type": "admin_response", "ok": True, "msg": f"Kicked {target_name}"})
        await broadcast_all({"type": "lobby_update", "lobby": GS.lobby_status(), "players": GS.player_list()})

async def handle_reconnect_check(ws, ws_id, ip):
    existing = GS.ip_map.get(ip)
    if existing:
        name = existing["name"]
        role = existing["role"]
        old_ws_id = existing["ws_id"]

        # Update ws_id mapping
        async with GS._lock:
            existing["ws_id"] = ws_id
            old_player = GS.players.pop(old_ws_id, None)
            if old_player:
                old_player["ws_id"]     = ws_id
                old_player["connected"] = True
                GS.players[ws_id]       = old_player
            else:
                GS.players[ws_id] = {
                    "ws_id": ws_id, "name": name, "role": role,
                    "connected": True, "status": "lobby",
                    "r": 0, "c": 0, "x": 0.0, "y": 0.0, "lives": config.PAC_LIVES if role=="pacman" else 0,
                    "powered": False, "power_end": 0, "score": 0,
                    "spawn_r": 0, "spawn_c": 0, "respawn_at": 0,
                    "dx": 0, "dy": 0, "queued_dx": 0, "queued_dy": 0, "next_move_at": 0, "invulnerable_until": 0,
                }

        payload = {
            "type": "reconnected",
            "ws_id": ws_id, "name": name, "role": role,
            "phase": GS.phase,
            "pac_lives": config.PAC_LIVES,
            "game_timer": config.GAME_TIMER,
            "power_duration": config.POWER_DURATION,
            "move_rate": config.MOVE_RATE,
            "tick_rate": config.TICK_RATE,
        }
        if GS.phase == GameState.PLAYING:
            payload.update({
                "grid":    GS.serialise_grid(),
                "cols":    GS.cols,
                "rows":    GS.rows,
                "players": GS.player_list(),
                "pellets": list(GS.power_pellets),
                "timer":   round(GS.time_left(), 1),
                "tick_rate": config.TICK_RATE,
            })
        await send(ws, payload)
        return True
    return False

# ──────────────────────────────────────────────
#  CONNECTION HANDLER
# ──────────────────────────────────────────────
async def handler(ws):
    ip    = ws.remote_address[0]
    ws_id = GS.new_ws_id()
    GS.connections[ws_id] = ws
    log.info(f"Connected: {ip} → {ws_id}")

    try:
        # Check if IP already registered
        reconnected = await handle_reconnect_check(ws, ws_id, ip)
        if not reconnected:
            await send(ws, {"type": "need_registration", "phase": GS.phase})

        async for raw in ws:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = data.get("type", "")

            if msg_type == "register":
                await handle_register(ws, ws_id, ip, data)
            elif msg_type == "move":
                await handle_move(ws, ws_id, data)
            elif msg_type == "admin":
                await handle_admin(ws, ws_id, data)
            elif msg_type == "ping":
                await send(ws, {"type": "pong"})

    except ConnectionClosed:
        pass
    finally:
        log.info(f"Disconnected: {ip} → {ws_id}")
        GS.connections.pop(ws_id, None)
        async with GS._lock:
            if ws_id in GS.players:
                GS.players[ws_id]["connected"] = False
        await broadcast_all({"type": "lobby_update", "lobby": GS.lobby_status(), "players": GS.player_list()})

# ──────────────────────────────────────────────
#  ENTRY POINT
# ──────────────────────────────────────────────
async def main():
    import socket
    import threading
    from http_server import start_http_server

    hostname = socket.gethostname()
    try:
        local_ip = socket.gethostbyname(hostname)
    except Exception:
        local_ip = "127.0.0.1"

    HTTP_PORT = config.PORT + 1  # e.g. 8766 for HTTP, 8765 for WS

    # Start HTTP server in background thread
    t = threading.Thread(target=start_http_server, args=(HTTP_PORT,), daemon=True)
    t.start()

    print("\n" + "="*60)
    print("  🎮  PAC-MAN LAN DEATHMATCH  —  Server Ready")
    print("="*60)
    print(f"  Your IP        : {local_ip}")
    print(f"  Game URL       : http://{local_ip}:{HTTP_PORT}")
    print(f"  WebSocket Port : {config.PORT}")
    print(f"  Map size       : {config.MAP_SIZE}")
    print(f"  Timer          : {config.GAME_TIMER}s  |  Pac lives: {config.PAC_LIVES}")
    print(f"  Move speed     : {config.MOVE_RATE} tiles/sec")
    print(f"  Admin password : {config.ADMIN_PASSWORD}")
    print("="*60)
    print("  Share the Game URL with all players on your LAN")
    print("="*60 + "\n")

    loop = asyncio.get_event_loop()
    loop.create_task(game_loop())

    async with websockets.serve(handler, config.HOST, config.PORT):
        await asyncio.Future()  # run forever

if __name__ == "__main__":
    asyncio.run(main())
