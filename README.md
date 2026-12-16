<sub><sup><i>AI copilot used</i></sup></sub>

# Lamp Control

Windows and Android app for LEDVANCE Bluetooth (SIG Mesh) bulbs. No official app or account needed.

**Download:** [Releases](https://github.com/Yakuzet/lamp-control/releases): `LampControl-1.2.0.apk` (Android), `LampControl-1.1.0-python.zip` (Windows)

## How to connect

1. On Windows, install Python 3.10+, then run:
   ```
   pip install -r requirements.txt
   pythonw lamp_control.pyw
   ```
2. Turn off your phone's Bluetooth, click **Pair bulb** and follow the steps. You may be asked to switch the bulb off and on 5 times (factory reset).
3. Android: on the PC, go to **Settings › Phone › Create file for phone**. Copy the file to the phone, tap **Import from file** in the app, then delete the file.

Android home screen widgets come in three sizes: 1×1 (tap to turn on/off), 2×2 (off button and a mode list you can scroll) and large (first 6 modes). Animations and the glass sound can be turned off under **Settings › Appearance**.

The bulb connects to one device at a time. `mesh_config.json` and `.lamp` files contain the bulb's keys; don't share them.

Not affiliated with LEDVANCE. License: MIT
