"""Isolated LAN, lease and clock fixtures. Never query the host network."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "feeds/r76s-core/files/usr/libexec/r76s/r76s-clients"))
observe, snapshot = api["observe"], api["snapshot"]
LAN = {"up": True, "l3_device": "br-lan", "ipv4-address": [{"address": "192.168.100.1", "mask": 24}]}
MAC = "00:1B:C5:00:10:12"
OTHER = "02:AB:CD:EF:00:01"
IP = "192.168.100.55"


def neighbour(addr=IP, key=MAC, state="REACHABLE", dev="br-lan"):
    return dict(lladdr=key.lower(), state=[state], dst=addr, dev=dev)


class ClientTests(unittest.TestCase):
    def test_dual_stack_and_oui(self):
        table = api["vendors"](["00:1B:C5\tDefault", "00:1B:C5:00:10:00/36\tOpenRB.com, Direct SIA"])
        rows = observe(LAN, [neighbour(), neighbour("fd00::2"), neighbour("fe80::2")],
                       [f"999 {MAC} {IP} printer *", f"0 {OTHER} 192.168.100.7 tablet *"],
                       [dict(mac=MAC, ifname="eth0", master="br-lan")], 5)
        data = snapshot({}, rows, 50, 5, table)
        self.assertEqual(len(data), 2)
        self.assertEqual(data[MAC]["ipv6"], ["fd00::2", "fe80::2"])
        self.assertEqual(data[MAC]["ipv4"], [IP])
        self.assertEqual(data[MAC]["host"], "printer")
        self.assertEqual(data[MAC]["interface"], "eth0")
        self.assertEqual(data[MAC]["vendor"], "OpenRB.com, Direct SIA")
        self.assertEqual(data[OTHER]["vendor"], "本地管理地址")
        self.assertEqual(data[OTHER]["status"], "unknown")

    def test_presence_requires_reachability(self):
        def tick(previous, stamp, epoch=None, state="REACHABLE"):
            rows = observe(LAN, [neighbour(state=state)], [], [], epoch)
            return snapshot(previous, rows, stamp, epoch, {})
        data = tick({}, 5, state="STALE")
        self.assertIsNone(data[MAC]["seen"])
        data = tick(data, 20)
        self.assertIsNone(data[MAC]["first"])
        data = tick(data, 35, 301)
        self.assertEqual(data[MAC]["duration"], 15)
        data = tick(data, 125, 391, "STALE")
        self.assertEqual(data[MAC]["status"], "online")
        data = tick(data, 126, 392, "PROBE")
        self.assertEqual(data[MAC]["status"], "offline")
        self.assertEqual(data[MAC]["last"], 301)
        data = tick(data, 145, 411)
        self.assertEqual(data[MAC]["first"], 301)
        self.assertEqual(data[MAC]["duration"], 0)
        data = snapshot(data, {}, 240, 506, {})
        self.assertEqual(data[MAC]["ipv4"], [])
        self.assertFalse(snapshot(data, {}, 90000, 90266, {}))

    def test_filters_collisions_and_capacity(self):
        rejected = [neighbour(dev="eth1"), neighbour("192.168.100.1"), neighbour("224.0.0.1"),
                    neighbour(state="FAILED"), neighbour(key="ff:ff:ff:ff:ff:ff"), neighbour(key="00:00:00:00:00:00")]
        self.assertEqual(observe(LAN, rejected, [f"123 {MAC} {IP} expired *",
            f"0 {MAC} 10.0.0.1 guest *", f"0 {OTHER} 192.168.100.255 bad *"], [], 123), {})
        rows = observe(LAN, [neighbour(key=OTHER, state="STALE"), neighbour()], [f"0 {OTHER} {IP} old *"], [], 200)
        self.assertEqual(list(rows), [MAC])
        rows = observe(LAN, [neighbour(f"fd00::{i:x}", f"00:01:02:03:{i//256:02x}:{i%256:02x}")
                             for i in range(800)], [], [], 200)
        self.assertEqual(len(rows), 512)

    def test_fail_closed_and_private_snapshot(self):
        with patch.dict(api["sample"].__globals__, query=lambda *a: dict(LAN, l3_device="bad dev")):
            with self.assertRaises(ValueError):
                api["sample"]()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clients"
            api["publish"](path, {"at": 1})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(TypeError):
                api["publish"](path, {"bad": set()})
            self.assertEqual(json.loads(path.read_text()), {"at": 1})
            self.assertEqual(list(path.parent.iterdir()), [path])
