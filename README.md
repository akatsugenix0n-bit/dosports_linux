# doSports WiFi – Linux

A full-featured Linux desktop application that replicates the **doSportsWiFi Android app** for use with an **ESP32-S3** acting as a Wi-Fi access point/router.

## Architecture

```
┌─────────────────────────────────┐      TCP (port 5555)
│  Linux PC (this app)            │ ◄────────────────────────┐
│  • PyQt6 GUI                    │                          │
│  • TCP Server (ServerThread)    │                          │
│  • Referee scoring              │                          │
│  • Round timer                  │  ┌───────────────────┐  │
└─────────────────────────────────┘  │  ESP32-S3          │  │
                                     │  • Wi-Fi AP/Router │──┘
  Linux connects to:                 │  • TCP Client      │
  ESP32-S3 Wi-Fi hotspot (SSID)      └────────────────────┘
```

**Workflow:**
1. ESP32-S3 creates a Wi-Fi hotspot (AP mode)
2. Linux machine connects to that hotspot
3. This app starts a TCP server on port 5555
4. ESP32-S3 (or slave ESP32s via the S3) connect to `<linux-IP>:5555`
5. Sensor hits are sent from ESP32 → Linux app parses and scores
6. Game state is broadcast back to all connected ESP32 clients

## Requirements

### NixOS (recommended)
```bash
nix-shell -p python3Packages.pyqt6 python3Packages.pygame --run 'python3 main.py'
```
Or use the provided `shell.nix`:
```bash
nix-shell
python3 main.py
```

### Other Linux distributions
```bash
pip install PyQt6 pygame  # pygame is optional (for sounds)
python3 main.py
```

## Running

```bash
# Basic launch
./run.sh

# Target a specific screen (e.g., screen 1)
./run.sh --screen 1

# Auto-launch clean spectator display on external HDMI display
./run.sh --cast

# Custom TCP port
./run.sh --port 8888

# Check dependencies & syntax
./run.sh --check
```

## Keyboard Shortcuts (Referee & Display Controls)

| Key | Action | Points / Effect |
|---|---|---|
| **`A`** | Red Punch | **+1 point** to Red |
| **`S`** | Red Chest Guard | **+2 points** to Red |
| **`D`** | Red Head Hit | **+3 points** to Red |
| **`R`** | Gam-Jeom to Red | **+1 point** to Blue, +1 Red Gam-Jeom |
| **`J`** | Blue Punch | **+1 point** to Blue |
| **`K`** | Blue Chest Guard | **+2 points** to Blue |
| **`L`** | Blue Head Hit | **+3 points** to Blue |
| **`U`** | Gam-Jeom to Blue | **+1 point** to Red, +1 Blue Gam-Jeom |
| **`Space`** | Start / Pause Timer | Toggles match clock |
| **`F9`** | Cycle Display Screen | Moves main control window across monitors |
| **`F10`** | Cast to HDMI TV | Toggles clean spectator scoreboard on HDMI screen |
| **`F11`** | Fullscreen Toggle | Toggles fullscreen / windowed |
| **`Esc`** | Exit / Quit | Prompts to close application |

## Automatic Dual-Display & HDMI Detection (Plug-and-Play)

The app now features **fully automatic HDMI detection**:
- **Zero Configuration Needed:** Simply plug an HDMI cable into your laptop connected to a TV or projector.
- **Auto-Detection on Launch:** If HDMI is already connected when you launch `./run.sh`, the clean spectator scoreboard opens automatically on the TV in full screen.
- **Dynamic Hotplug at Runtime:** If you plug in the HDMI cable while a match is ongoing, the system detects it within a second and immediately projects the live spectator scoreboard to the TV.
- **Auto-Close on Unplug:** When the HDMI cable is unplugged, the spectator window closes automatically.
- **Manual Control Overrides:** You can still press <kbd>F10</kbd> or click the button to manually start/stop casting or test in preview mode.
- **Settings Toggle:** You can enable or disable automatic detection anytime in the Settings dialog.

## Layout

- **Left Side:** Red Scoring Buttons (`+1 Punch [A]`, `+2 Chest [S]`, `+3 Head [D]`, `Gam-Jeom [R]`, `−1 Deduct`)
- **Center-Left:** Red Score Display (Player name, Huge score, Gam-Jeom count, Round wins)
- **Center:** Match Clock (Round X of Y, Bout & Court, 90pt Timer, Start/Pause/Reset)
- **Center-Right:** Blue Score Display (Player name, Huge score, Gam-Jeom count, Round wins)
- **Right Side:** Blue Scoring Buttons (`+1 Punch [J]`, `+2 Chest [K]`, `+3 Head [L]`, `Gam-Jeom [U]`, `−1 Deduct`)
- **Bottom Bar:** Match Controls (`TIMEOUT`, `VIDEO REVIEW`, `RSC`, `NEXT ROUND`, `RESET`, `SETTINGS`, `QUIT`, Server Status)

## ESP32-S3 Protocol

### Messages FROM ESP32 → Linux app

Plain text messages, newline (`\n`) delimited:

| Code | Meaning | Points |
|---|---|---|
| `RI1` – `RI4`, `RO1` – `RO3`, `RCN_received` | Red chest guard hit | **+2 points** to Red |
| `RHN_received` | Red head hit | **+3 points** to Red |
| `BI1` – `BI4`, `BO1` – `BO3`, `BCN_received` | Blue chest guard hit | **+2 points** to Blue |
| `BHN_received` | Blue head hit | **+3 points** to Blue |
| `ROUND_CHANGE` | Advance to next round |
| `ROUND_END_ADJUSTMENT` | Round end adjustment event |
| `POWER_RED` / `POWER_BLUE` | Power event |
| `RED_GAM_T` | Red gam-t event |
| `REFEREE_BLUE_I_DONE` | Referee done signal |

Also accepts **JSON** format:
```json
{"type": "sensor_hit", "code": "RI1"}
{"type": "status", "client_version": "1.0"}
```

### Messages FROM Linux app → ESP32

JSON game state broadcast after every change:
```json
{
  "nameRed": "Red Player",
  "nameBlue": "Blue Player",
  "boutNumber": 1,
  "courtNumber": 1,
  "roundLength": 120,
  "totalRound": 3,
  "scoreRed": 5,
  "scoreBlue": 3,
  "redHits": 4,
  "currentRound": 2,
  "roundWinRed": 1,
  "roundWinBlue": 0,
  "timerText": "01:45",
  "timeRemaining": 105,
  "isRunning": true,
  "tecRed": 0,
  "tecBlue": 0,
  "roundWinner": "",
  "vrRed": false,
  "vrBlue": false,
  "testMode": false
}
```

## ESP32-S3 Firmware Notes

Your ESP32-S3 firmware should:
1. Start in **AP mode** (Wi-Fi hotspot)
2. On boot, **connect as TCP client** to the IP of the Linux machine on port 5555
   - The Linux machine's IP on the ESP32 hotspot is typically `192.168.4.2`
3. Send sensor hit codes as plain text terminated with `\n`
4. Parse the incoming JSON game state for display/feedback

### Minimal ESP32 Arduino sketch connection:
```cpp
WiFiClient client;
client.connect("192.168.4.2", 5555);  // Linux app IP on the AP subnet
client.println("RI1");                // Send sensor hit
```

## Sound Files

Place optional sound files in `sounds/`:
- `sounds/bronze_bell.ogg`
- `sounds/sound_click.wav`
- `sounds/sound_horn.ogg`
- `sounds/sound_kick.mp3`

Requires `pygame` to be installed. Sounds are skipped gracefully if missing.

## Project Structure

```
dosports_linux/
├── main.py          # Main application (all-in-one)
├── shell.nix        # Nix development shell
├── run.sh           # Convenience run script
├── README.md        # This file
└── sounds/          # Optional sound files
    ├── bronze_bell.ogg
    ├── sound_click.wav
    ├── sound_horn.ogg
    └── sound_kick.mp3
```
