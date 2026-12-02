# fire_notify

Raspberry Pi arcade-button messenger for Rocket.Chat and Threema, with Gotify
keep-alives. Buttons connect directly to GPIO; no USB joystick/encoder board or
pygame is required.

## Wiring

Shut down the Pi and disconnect power before wiring. Use two normally-open
momentary switches on a standard Raspberry Pi 40-pin GPIO header:

| Action/config section | BCM GPIO | Physical header pin | Other switch terminal |
| --- | --- | --- | --- |
| Rocket.Chat / `[GPIO_17]` | GPIO17 | 11 | GND (for example pin 6) |
| Threema / `[GPIO_23]` | GPIO23 | 16 | GND (for example pin 9) |

```text
GPIO17 (pin 11) ---- [normally-open button] ---- GND (pin 6)
GPIO23 (pin 16) ---- [normally-open button] ---- GND (pin 9)
```

For switches with COM/NO/NC terminals, use COM and NO; leave NC disconnected.
Disconnect the old joystick board completely from the switches. If the arcade
buttons have lighting terminals, leave those disconnected from the GPIO wiring.
Never connect a GPIO input to 5 V or an external power source.

The program uses **BCM numbering**, internal pull-up resistors, and 50 ms
software debounce. No external pull-up resistor is needed: an open switch reads
high, and pressing it connects the GPIO to ground (active low).

Each `[GPIO_<number>]` configuration section directly selects that BCM GPIO
input, not a physical header pin. Only configured inputs are initialized; no
separate button-to-GPIO mapping is needed. To migrate an existing configuration,
rename `[Button_11]` to `[GPIO_17]` and `[Button_10]` to `[GPIO_23]`.
Each press sends one configured notification; holding or releasing a button does
not send another. Both notification types remain configurable per button.

## Running

On Raspberry Pi OS, run these commands from the repository directory. Install
the native GPIO backend through `apt`, then install the project dependencies
from `requirements.txt` in a virtual environment:

```sh
sudo apt update
sudo apt install python3-venv python3-lgpio
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python fire_notify.py --test
```

`--system-site-packages` makes the `apt`-installed `lgpio` backend available
inside the virtual environment. Activate the environment with
`. .venv/bin/activate` in each new shell before running the script. The user
running the program must have GPIO access (normally provided by membership in
the `gpio` group on Raspberry Pi OS).

Test mode logs presses and releases with their BCM GPIO number without
sending messages. After checking both buttons, edit `config.ini` with your
notification credentials, destinations, and messages, then run:

```sh
python fire_notify.py
```

Press Ctrl+C to exit either mode; GPIO resources are released on exit.

## Running with systemd

The example `fire_notify.service` runs as a dedicated, unprivileged user with
GPIO access. It expects the script and configuration in `/opt/fire_notify` and
uses a virtual environment at `/opt/fire_notify/.venv`, created below with
access to the system `lgpio` backend installed above. No shell activation is
needed for systemd: `ExecStart` selects the virtual environment's Python
directly. If using another location, adjust `ExecStart` and `WorkingDirectory`.
The unit also provides a writable runtime directory for lgpio notification pipes
without giving the service write access to its application or configuration.

After editing `config.ini`, run these installation commands once from the
repository directory (installing the configuration replaces any existing copy):

```sh
sudo useradd --system --user-group --no-create-home --groups gpio fire-notify
sudo install -d -m 755 /opt/fire_notify
sudo install -m 644 fire_notify.py /opt/fire_notify/fire_notify.py
sudo install -m 644 requirements.txt /opt/fire_notify/requirements.txt
sudo install -o root -g fire-notify -m 640 config.ini /opt/fire_notify/config.ini
sudo python3 -m venv --system-site-packages /opt/fire_notify/.venv
sudo /opt/fire_notify/.venv/bin/python -m pip install -r /opt/fire_notify/requirements.txt
sudo install -m 644 fire_notify.service /etc/systemd/system/fire_notify.service
sudo systemctl daemon-reload
sudo systemctl enable --now fire_notify.service
```

Control the service and view its logs:

```sh
sudo systemctl status fire_notify.service
sudo systemctl stop fire_notify.service
sudo systemctl start fire_notify.service
sudo systemctl restart fire_notify.service
sudo journalctl -u fire_notify.service -f
```

Stop and restart send SIGTERM. The script exits successfully and closes its GPIO
devices, including when interrupted during a notification request. Restart
starts a fresh process and reloads `config.ini`; queued or interrupted
notifications are not replayed. Unexpected failures are automatically restarted
after five seconds; an explicit stop leaves the service stopped.

Run `sudo systemctl daemon-reload` after changing the unit file, then restart the
service. Stop the service before running `--test` manually so only one process
uses the GPIO inputs.
