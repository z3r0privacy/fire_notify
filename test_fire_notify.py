import configparser
import signal
import unittest
from queue import Empty, Queue
from unittest.mock import Mock, patch

from gpiozero import Button
from gpiozero.pins.mock import MockFactory

import fire_notify


class GPIOButtonTests(unittest.TestCase):
  def setUp(self):
    self.config = configparser.ConfigParser()
    self.config.read_dict({
      "GPIO_17": {
        "implementation": "RocketChat", "channel": "#alerts", "message": "Fire"
      },
      "GPIO_23": {
        "implementation": "Threema", "phone": "41123456789", "message": "Help"
      },
      "RocketChat": {},
      "Threema": {},
      "Gotify": {"interval": "900"}
    })
    self.print_mock = patch("builtins.print").start()
    self.addCleanup(patch.stopall)

  def test_gpio_wiring_events_and_cleanup_in_both_modes(self):
    self.config["GPIO_22"] = dict(self.config["GPIO_17"])
    for test_mode in (False, True):
      with self.subTest(test_mode=test_mode):
        factory = MockFactory()
        self.addCleanup(factory.close)
        buttons = []

        def create_button(*args, **kwargs):
          button = Button(*args, pin_factory=factory, **kwargs)
          buttons.append(button)
          return button

        def exercise_inputs(events, *args):
          expected = []
          for pin in (17, 23, 22):
            self.assertTrue(factory.pin(pin).state)
            self.assertEqual(factory.pin(pin).pull, "up")
            self.assertEqual(factory.pin(pin).bounce, 0.05)
            factory.pin(pin).drive_low()
            factory.pin(pin).drive_low()
            factory.pin(pin).drive_high()
            expected.extend([(pin, True), (pin, False)])
          actual = [events.get_nowait() for _ in expected]
          self.assertEqual(actual, expected)
          self.assertTrue(events.empty())

        argv = ["fire_notify.py"] + (["--test"] if test_mode else [])
        with patch("sys.argv", argv), \
             patch.object(fire_notify, "load_config", return_value=self.config), \
             patch.object(fire_notify, "Button", side_effect=create_button), \
             patch.object(fire_notify, "run_test_mode", side_effect=exercise_inputs) as test, \
             patch.object(fire_notify, "run_messenger_mode", side_effect=exercise_inputs) as messenger:
          fire_notify.main()
        self.assertEqual(test.call_count, int(test_mode))
        self.assertEqual(messenger.call_count, int(not test_mode))
        self.assertTrue(all(button.closed for button in buttons))

  def test_invalid_or_missing_gpio_sections_fail_explicitly(self):
    for section in ("GPIO_", "GPIO_bad", "GPIO_-1", "GPIO_017", "Button_10"):
      with self.subTest(section=section):
        config = configparser.ConfigParser()
        config[section] = {}
        with self.assertRaisesRegex(ValueError, "GPIO"):
          fire_notify.configured_gpio_pins(config)

  def test_gpio_cleanup_when_messenger_fails(self):
    factory = MockFactory()
    self.addCleanup(factory.close)
    buttons = []

    def create_button(*args, **kwargs):
      button = Button(*args, pin_factory=factory, **kwargs)
      buttons.append(button)
      return button

    with patch("sys.argv", ["fire_notify.py"]), \
         patch.object(fire_notify, "load_config", return_value=self.config), \
         patch.object(fire_notify, "Button", side_effect=create_button), \
         patch.object(fire_notify, "run_messenger_mode", side_effect=RuntimeError("Network failed")):
      with self.assertRaisesRegex(RuntimeError, "Network failed"):
        fire_notify.main()
    self.assertTrue(all(button.closed for button in buttons))

  def test_messenger_routes_presses_and_keeps_alive_while_idle(self):
    events = Mock()
    events.get.side_effect = [
      (17, True), (17, False), (23, True), (23, False), Empty(), KeyboardInterrupt()
    ]
    with patch.object(fire_notify, "send_rocketchat") as rocketchat, \
         patch.object(fire_notify, "send_threema") as threema, \
         patch.object(fire_notify, "refresh_threema_credits") as credits, \
         patch.object(fire_notify, "send_keepalive") as keepalive, \
         patch.dict(fire_notify.GOTIFY_CFG, {}, clear=True):
      fire_notify.run_messenger_mode(events, self.config)
    rocketchat.assert_called_once_with(self.config["RocketChat"], "#alerts", "Fire")
    threema.assert_called_once_with(self.config["Threema"], "41123456789", "Help")
    self.assertEqual(credits.call_count, 2)
    self.assertEqual(keepalive.call_count, 5)

  def test_sigterm_exits_cleanly_and_releases_gpio_in_both_modes(self):
    self.config["Threema"].update({
      "base_url": "https://example.invalid", "api_identity": "*TEST", "secret": "test"
    })
    for test_mode in (False, True):
      with self.subTest(test_mode=test_mode):
        factory = MockFactory()
        self.addCleanup(factory.close)
        buttons = []
        previous_handler = signal.getsignal(signal.SIGTERM)

        def create_button(*args, **kwargs):
          button = Button(*args, pin_factory=factory, **kwargs)
          buttons.append(button)
          return button

        def terminate(*args, **kwargs):
          handler = signal.getsignal(signal.SIGTERM)
          self.assertIs(handler, fire_notify.handle_shutdown)
          signal.raise_signal(signal.SIGTERM)

        # Exercise SIGTERM while idle in test mode and during startup HTTP in messenger mode.
        events = Queue()
        argv = ["fire_notify.py"] + (["--test"] if test_mode else [])
        with patch("sys.argv", argv), \
             patch.object(fire_notify, "load_config", return_value=self.config), \
             patch.object(fire_notify, "Button", side_effect=create_button), \
             patch.object(fire_notify, "Queue", return_value=events), \
             patch.object(events, "get", side_effect=terminate), \
             patch.object(fire_notify.r, "get", side_effect=terminate), \
             patch.dict(fire_notify.GOTIFY_CFG, {}, clear=True):
          with self.assertRaises(SystemExit) as stopped:
            fire_notify.main()
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(len(buttons), 2)
        self.assertTrue(all(button.closed for button in buttons))
        self.assertIs(signal.getsignal(signal.SIGTERM), previous_handler)

  def test_gotify_does_not_swallow_shutdown(self):
    with patch.dict(fire_notify.GOTIFY_CFG, {"base_url": "https://example.invalid", "token": "test"}), \
         patch.object(fire_notify.r, "post", side_effect=SystemExit(0)):
      with self.assertRaises(SystemExit):
        fire_notify._send_gotify("keep_alive", "ping")

  def test_gotify_still_reports_network_errors(self):
    with patch.dict(fire_notify.GOTIFY_CFG, {"base_url": "https://example.invalid", "token": "test"}), \
         patch.object(fire_notify.r, "post", side_effect=fire_notify.r.ConnectionError("Offline")):
      fire_notify._send_gotify("keep_alive", "ping")
    self.print_mock.assert_any_call("ERROR: GOTIFIY FAILED, NO MORE NOTIFIER AVAILABLE")

  def test_diagnostic_mode_reports_press_and_release(self):
    events = Mock()
    events.get.side_effect = [(17, True), (17, False), (23, True), KeyboardInterrupt()]
    fire_notify.run_test_mode(events, [17, 23])
    self.print_mock.assert_any_call("[PRESSED] GPIO_17 -> ON")
    self.print_mock.assert_any_call("[RELEASED] GPIO_17 -> OFF")
    self.print_mock.assert_any_call("[PRESSED] GPIO_23 -> ON")


if __name__ == "__main__":
  unittest.main()
