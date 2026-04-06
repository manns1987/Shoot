import time
import unittest
from unittest import mock

import config
import server


def make_open_grid(rows=7, cols=7):
    grid = [[server.TILE_EMPTY for _ in range(cols)] for _ in range(rows)]
    for r in range(rows):
        grid[r][0] = grid[r][cols - 1] = server.TILE_WALL
    for c in range(cols):
        grid[0][c] = grid[rows - 1][c] = server.TILE_WALL
    return grid


class SpawnSelectionTests(unittest.TestCase):
    def test_pick_join_spawn_avoids_alive_occupied_cells(self):
        grid = make_open_grid()
        players = [
            {"role": "ghost", "status": "alive", "r": 3, "c": 3},
            {"role": "pacman", "status": "alive", "r": 2, "c": 2},
        ]

        with mock.patch("server.random.shuffle", lambda seq: None), \
             mock.patch("server.random.random", return_value=0):
            spawn = server.pick_join_spawn(grid, 7, 7, "pacman", players)

        self.assertNotEqual(spawn, (3, 3))
        self.assertNotEqual(spawn, (2, 2))

    def test_pick_join_spawn_prefers_distance_from_enemies(self):
        grid = make_open_grid()
        players = [{"role": "ghost", "status": "alive", "r": 1, "c": 1}]

        with mock.patch("server.random.shuffle", lambda seq: None), \
             mock.patch("server.random.random", return_value=0):
            spawn = server.pick_join_spawn(grid, 7, 7, "pacman", players)

        self.assertEqual(spawn, (5, 5))


class GameStateTests(unittest.TestCase):
    def setUp(self):
        self.gs = server.GameState()
        self.gs.grid = make_open_grid()
        self.gs.rows = len(self.gs.grid)
        self.gs.cols = len(self.gs.grid[0])

    def test_add_late_joiner_sets_safe_state_and_invulnerability(self):
        self.gs.players = {
            "ghost1": {
                "ws_id": "ghost1",
                "name": "Ghost",
                "role": "ghost",
                "connected": True,
                "status": "alive",
                "r": 1,
                "c": 1,
                "score": 0,
            },
            "pac1": {
                "ws_id": "pac1",
                "name": "Pac",
                "role": "pacman",
                "connected": True,
                "status": "lobby",
                "r": 0,
                "c": 0,
                "lives": 0,
                "powered": False,
                "power_end": 0,
                "score": 0,
                "spawn_r": 0,
                "spawn_c": 0,
                "respawn_at": 0,
                "dx": 0,
                "dy": 0,
                "queued_dx": 0,
                "queued_dy": 0,
                "next_move_at": 0,
                "invulnerable_until": 0,
            },
        }

        with mock.patch("server.random.shuffle", lambda seq: None), \
             mock.patch("server.random.random", return_value=0):
            player = self.gs.add_late_joiner("pac1")

        self.assertEqual(player["status"], "alive")
        self.assertEqual(player["lives"], config.PAC_LIVES)
        self.assertGreater(player["invulnerable_until"], time.time())
        self.assertNotEqual((player["r"], player["c"]), (1, 1))

    def test_player_list_includes_invulnerable_flag(self):
        now = time.time()
        self.gs.players = {
            "p1": {
                "ws_id": "p1",
                "name": "Pac",
                "role": "pacman",
                "connected": True,
                "status": "alive",
                "r": 2,
                "c": 2,
                "invulnerable_until": now + 5,
            },
            "p2": {
                "ws_id": "p2",
                "name": "Ghost",
                "role": "ghost",
                "connected": True,
                "status": "alive",
                "r": 4,
                "c": 4,
                "invulnerable_until": now - 1,
            },
        }

        players = {p["ws_id"]: p for p in self.gs.player_list()}

        self.assertTrue(players["p1"]["invulnerable"])
        self.assertFalse(players["p2"]["invulnerable"])

    def test_respawn_pacman_moves_to_new_safe_spawn(self):
        self.gs.players = {
            "ghost1": {
                "ws_id": "ghost1",
                "name": "Ghost",
                "role": "ghost",
                "connected": True,
                "status": "alive",
                "r": 1,
                "c": 1,
                "score": 0,
            },
            "pac1": {
                "ws_id": "pac1",
                "name": "Pac",
                "role": "pacman",
                "connected": True,
                "status": "respawning",
                "r": 3,
                "c": 3,
                "lives": 2,
                "powered": False,
                "power_end": 0,
                "score": 0,
                "spawn_r": 3,
                "spawn_c": 3,
                "respawn_at": 999,
                "dx": 1,
                "dy": 0,
                "queued_dx": 0,
                "queued_dy": 1,
                "next_move_at": 0,
                "invulnerable_until": 10,
            },
        }

        with mock.patch("server.random.shuffle", lambda seq: None), \
             mock.patch("server.random.random", return_value=0):
            player = self.gs.respawn_pacman("pac1", now=123.0)

        self.assertEqual(player["status"], "alive")
        self.assertEqual((player["r"], player["c"]), (5, 5))
        self.assertEqual(player["spawn_r"], 5)
        self.assertEqual(player["spawn_c"], 5)
        self.assertEqual(player["queued_dx"], 0)
        self.assertEqual(player["queued_dy"], 0)
        self.assertEqual(player["next_move_at"], 123.0)
        self.assertEqual(player["invulnerable_until"], 0)


if __name__ == "__main__":
    unittest.main()
