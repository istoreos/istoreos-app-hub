import subprocess
import unittest
from pathlib import Path


class LuCIBehavior(unittest.TestCase):
    def test_luci_behavior(self):
        base = Path(__file__).resolve().parents[1]
        subprocess.run(['lua', str(base / 'tests/luci_behavior.lua'),
                        str(base / 'luci-app-octop/luasrc')], check=True)


if __name__ == '__main__':
    unittest.main()
