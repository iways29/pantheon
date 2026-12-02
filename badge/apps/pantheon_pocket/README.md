# Pantheon Pocket

A handheld console for the Pantheon brain: judge held facts, watch your AIs and log focus time.

## Screens

Move between screens with LEFT / RIGHT.

| Screen | What it does | Hardware used |
| --- | --- | --- |
| **Pulse** | A live brain orb. The core shows your fact count, there's one node per connected AI, and packets travel along a link when that AI used the brain recently. Spin the badge and the orb spins with you. | Gyroscope, accelerometer |
| **Judge** | Facts the judge is holding for you, as a stack of cards. Hold SELECT to approve or hold BACK to refuse; the hold stops accidental decisions. UP / DOWN flips between cards. | Touch pad |
| **Agents** | Every AI connected to the brain, with a green pulse if it used the brain in the last 15 minutes. | — |
| **Focus** | Lay the badge face-down to start a deep-work timer, and the screen dims. Flip it back and the minutes are logged to Pantheon. | Accelerometer, backlight |
| **Beacon** | Hold it near another badge running Pantheon Pocket to swap cards. Each person you meet is queued as a lead for Pantheon. | Badge-to-badge radio link |

It also does these things on every screen:

- **Shake to sync** with Pantheon right away. It also syncs every 60 seconds.
- **Auto brightness:** the ambient light sensor drives the backlight.
- **Case LEDs:** they breathe when facts are waiting for you, one LED per waiting fact. Otherwise each LED is one AI and lights up when it's active. They chase on sync, flash on approve, and sparkle when you meet someone.
- **Offline queue:** approvals, focus sessions and leads are saved on the badge and sent when Wi-Fi is back.

## Setup

Add these to `secrets.py` on the badge:

```python
WIFI_SSID = "..."
WIFI_PASSWORD = "..."
PANTHEON_URL = "https://your-pantheon.vercel.app"
PANTHEON_TOKEN = "..."      # a badge-only token
BADGE_NAME = "Captain"
BADGE_ORG = "The Unreal Lab"
BADGE_LINK = "https://..."  # shared when you swap cards
```

With no `PANTHEON_URL` the app runs in **demo mode** with sample data. Pantheon needs the three small endpoints described in `BRIDGE.md`.
