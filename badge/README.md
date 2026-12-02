# Badge apps

MicroPython apps for the GitHub Universe 2026 badge (Badger 2350).

- `apps/pantheon_pocket/`: a handheld console for Pantheon. It decides held
  approvals, shows the agents and their activity, logs focus sessions and
  swaps cards with nearby badges. It runs in demo mode until the badge
  endpoints exist (`apps/pantheon_pocket/BRIDGE.md`).
- `apps/comet_drift/`: a game you steer by tilting the badge.

## Install

1. Plug the badge in and double-tap RESET. A drive named **BADGER** appears.
2. Copy each folder in `apps/` into the drive's `apps/` folder.
3. Copy `secrets.example.py` to the root of the drive as `secrets.py`, then
   fill it in. Never commit the real one.
4. Eject the drive and press RESET.
