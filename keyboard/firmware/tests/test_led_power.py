"""Run the strip driver on the host with a fake clock, GPIOs, work queue and SPI strip."""

from pathlib import Path
import subprocess
import tempfile
import unittest


class LedPowerTest(unittest.TestCase):
    def test_power_sequence(self):
        with tempfile.TemporaryDirectory() as folder:
            # led_power.c supplies the API stand-ins. Keep them out of production builds.
            for name in ("zephyr/device.h", "zephyr/drivers/gpio.h", "zephyr/drivers/led_strip.h",
                         "zephyr/kernel.h", "zmk/event_manager.h", "zmk/events/position_state_changed.h",
                         "zmk/rgb_underglow.h", "zmk/workqueue.h"):
                header = Path(folder, name)
                header.parent.mkdir(exist_ok=True, parents=True)
                header.touch()
            exe = Path(folder, "led_power")
            subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-I", folder,
                            Path(__file__).with_name("led_power.c"), "-o", exe], check=True)
            subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
