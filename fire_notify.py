import argparse
import configparser
import os
import pygame
import requests as r
from datetime import datetime, timedelta

# Allow background joystick events and force headless dummy display driver
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

CONFIG_FILE = "config.ini"

LAST_GOTIFY_EVENT = None
LAST_THREEMA_CREDITS = None
GOTIFY_CFG = {}


def load_config():
  """Loads configuration from config.ini, creating it first if missing."""
  if not os.path.exists(CONFIG_FILE):
    raise Exception("Config file not found")

  config = configparser.ConfigParser()
  config.read(CONFIG_FILE)
  return config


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
  except:
    print("ERROR: GOTIFIY FAILED, NO MORE NOTIFIER AVAILABLE")

def send_keepalive():
  global LAST_GOTIFY_EVENT
  global GOTIFY_CFG

  if not LAST_GOTIFY_EVENT or (datetime.now() - LAST_GOTIFY_EVENT).total_seconds() > int(GOTIFY_CFG["interval"]):
    _send_gotify("keep_alive", "ping")
    LAST_GOTIFY_EVENT = datetime.now()

def run_test_mode(joystick):
  """Runs the diagnostic loop to log all button presses and releases."""
  print("\n--- RUNNING IN TEST MODE ---")
  print(f"Total available buttons: {joystick.get_numbuttons()}")
  print("Press any physical arcade button to see its index. Press Ctrl+C to exit.\n")

  try:
    while True:
      pygame.event.pump()
      for event in pygame.event.get():
        if event.type == pygame.JOYBUTTONDOWN:
          print(f"[PRESSED] Button index {event.button} -> ON")
        elif event.type == pygame.JOYBUTTONUP:
          print(f"[RELEASED] Button index {event.button} -> OFF")
  except KeyboardInterrupt:
    print("\nExiting test mode.")


def run_messenger_mode(joystick, config):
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
      pygame.event.pump()
      for event in pygame.event.get():
        if event.type == pygame.JOYBUTTONDOWN:
          print(f"Log: Button {event.button} pressed down")
          btn = f"Button_{event.button}"
          if not btn in config:
            print(f"Button {btn} not configured")
            continue
          if config.get(btn, "implementation") == "Threema":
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

  config = load_config()

  pygame.init()
  pygame.display.set_mode((1, 1))
  pygame.joystick.init()

  if pygame.joystick.get_count() == 0:
    print(
        "Error: No USB joystick/encoder detected. Please check physical USB"
        " connection."
    )
    pygame.quit()
    return

  joystick = pygame.joystick.Joystick(0)
  joystick.init()
  print(f"Connected to USB Controller: {joystick.get_name()}")

  # Branch based on whether --test flag was passed
  if args.test:
    run_test_mode(joystick)
  else:
    run_messenger_mode(joystick, config)

  pygame.quit()


if __name__ == "__main__":
  main()

