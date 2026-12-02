import argparse
import configparser
import os
import signal
import requests as r
from contextlib import ExitStack
from datetime import datetime
from functools import partial
from queue import Empty, Queue
from gpiozero import Button

CONFIG_FILE = "config.ini"

LAST_GOTIFY_EVENT = None
LAST_THREEMA_CREDITS = None
GOTIFY_CFG = {}


def handle_shutdown(signum, frame):
  raise SystemExit(0)


def load_config():
  """Loads configuration from config.ini."""
  if not os.path.exists(CONFIG_FILE):
    raise Exception("Config file not found")

  config = configparser.ConfigParser()
  config.read(CONFIG_FILE)
  return config


def configured_gpio_pins(config):
  pins = []
  for section in config.sections():
    if not section.startswith("GPIO_"):
      continue
    suffix = section.removeprefix("GPIO_")
    if not suffix.isascii() or not suffix.isdecimal() or str(int(suffix)) != suffix:
      raise ValueError(f"Invalid GPIO section [{section}]; use [GPIO_<BCM pin>], e.g. [GPIO_23]")
    pins.append(int(suffix))
  if not pins:
    raise ValueError("No GPIO inputs configured; add sections such as [GPIO_17] and [GPIO_23]")
  return pins


def send_rocketchat(conf, channel, text):
  text = text.replace("[nl]", "\n")
  body = {
    "channel": channel,
    "text": text
  }
  headers = {
    "X-User-Id": conf['user'],
    "X-Auth-Token": conf['token']
  }
  send_res = r.post(f"{conf['base_url']}/api/v1/chat.postMessage", json=body, headers=headers)
  if not send_res.ok:
    print(f"Failed to send Rocket.Chat: {send_res.content} - Notify Gotify")
    _send_gotify("Rocket.Chat failed", f"{send_res.status}: {send_res.content}")
  else:
    print(f"Informed {channel} via Rocket.Chat")

def refresh_threema_credits(conf):
  res = r.get(f"{conf['base_url']}/credits", params={"from":conf['api_identity'], "secret":conf['secret']})
  if res.ok:
    print(f"Remaining Threema credits: {res.json()}")
    if res.json() <= conf.getint('low_credits_warn'):
      _send_gotify("Low Threema Credits", f"Remaining: {res.json()}")
  else:
    _send_gotify("Threema Credits failed", f"{res.status}: {res.content}")

def send_threema(conf, phone, text):
  msgblock = {
    "from": conf['api_identity'],
    "secret": conf['secret'],
    "phone": phone,
    "text": text
  }
  send_res = r.post(f"{conf['base_url']}/send_simple", data=msgblock, headers={"content-type":"application/x-www-form-urlencoded"})
  if not send_res.ok:
    print(f"Failed to send Threema: {send_res.content} - Notify Gotify")
    _send_gotify("Threema failed", f"{send_res.status}: {send_res.content}")
  else:
    print(f"informed {phone} via Threema")

def _send_gotify(title, message):
  global GOTIFY_CFG
  msg = {
    "title": title,
    "message": message
  }
  try:
    r.post(f"{GOTIFY_CFG['base_url']}/message", json=msg, headers={"X-Gotify-Key": GOTIFY_CFG["token"]})
  except r.RequestException:
    print("ERROR: GOTIFIY FAILED, NO MORE NOTIFIER AVAILABLE")

def send_keepalive():
  global LAST_GOTIFY_EVENT
  global GOTIFY_CFG

  if not LAST_GOTIFY_EVENT or (datetime.now() - LAST_GOTIFY_EVENT).total_seconds() > int(GOTIFY_CFG["interval"]):
    _send_gotify("keep_alive", "ping")
    LAST_GOTIFY_EVENT = datetime.now()

def run_test_mode(events, pins):
  """Runs the diagnostic loop to log all button presses and releases."""
  print("\n--- RUNNING IN TEST MODE ---")
  print(f"Total available buttons: {len(pins)}")
  print("Press a GPIO button to see its pin. Press Ctrl+C to exit.\n")

  try:
    while True:
      pin, pressed = events.get()
      if pressed:
        print(f"[PRESSED] GPIO_{pin} -> ON")
      else:
        print(f"[RELEASED] GPIO_{pin} -> OFF")
  except KeyboardInterrupt:
    print("\nExiting test mode.")


def run_messenger_mode(events, config):
  """Runs the normal messenger app loop."""

  global GOTIFY_CFG

  rocketchat_cfg = config["RocketChat"]
  threema_cfg = config["Threema"]
  GOTIFY_CFG.update(config['Gotify'])

  print("\n--- RUNNING IN MESSENGER MODE ---")
  print(
      f"Listening for inputs on Buttons"
  )
  print("Press Ctrl+C to stop.\n")

  refresh_threema_credits(threema_cfg)

  try:
    while True:
      try:
        pin, pressed = events.get(timeout=0.1)
      except Empty:
        pressed = False
      if pressed:
        print(f"Log: GPIO_{pin} pressed down")
        btn = f"GPIO_{pin}"
        if not btn in config:
          print(f"Button {btn} not configured")
        elif config.get(btn, "implementation") == "Threema":
          send_threema(threema_cfg, config.get(btn, "phone"), config.get(btn, "message"))
          refresh_threema_credits(threema_cfg)
        elif config.get(btn, "implementation") == "RocketChat":
          send_rocketchat(rocketchat_cfg, config.get(btn, "channel"), config.get(btn, "message"))
        else:
          print(f"Smth went wrong with {btn} -> gotify")
          # todo gotify
      send_keepalive()
  except KeyboardInterrupt:
    print("\nExiting application.")


def main():
  # Setup command-line argument parsing
  parser = argparse.ArgumentParser(
      description="Arcade Button Messenger & Tester for Raspberry Pi"
  )
  parser.add_argument(
      "--test",
      action="store_true",
      help="Run in test mode to log all button press/release events.",
  )
  args = parser.parse_args()

  with ExitStack() as stack:
    previous_handler = signal.signal(signal.SIGTERM, handle_shutdown)
    stack.callback(signal.signal, signal.SIGTERM, previous_handler)

    config = load_config()
    pins = configured_gpio_pins(config)
    events = Queue()

    for pin in pins:
      button = stack.enter_context(Button(pin, pull_up=True, bounce_time=0.05))
      button.when_pressed = partial(events.put, (pin, True))
      button.when_released = partial(events.put, (pin, False))
      print(f"Listening on GPIO_{pin}")

    if args.test:
      run_test_mode(events, pins)
    else:
      run_messenger_mode(events, config)


if __name__ == "__main__":
  main()

