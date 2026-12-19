"""Synthetic legacy uImage tests. No hardware access or release artifacts."""
import hashlib
import struct
import unittest
from unittest.mock import patch
import zlib

try:
    from . import r76s_boot_script as boot
except ImportError:
    import r76s_boot_script as boot


def frame(data):
    header = struct.pack(">7I4B32s",0x27051956,0,1,len(data),0,0,zlib.crc32(data),5,2,6,0,b"")
    return header[:4]+struct.pack(">I",zlib.crc32(header))+header[8:]+data


class BootScriptTests(unittest.TestCase):
    def test_retarget_preserves_component_framing(self):
        body = boot.ROOT+b"\n"+boot.LOAD+b"\n"
        payload = frame(struct.pack(">II",len(body),0)+body)
        with patch.object(boot,"SOURCE_SHA256",hashlib.sha256(body).hexdigest()):
            result = boot.retarget(payload)
            self.assertEqual(struct.unpack_from(">II",result,64),(len(body),0))
            self.assertEqual(boot.checked_script(result,True),boot.GPT_ROOT+b"\n"+boot.GPT_LOAD+b"\n")
            for index in (0,4,24,64,68,72,-1):
                damaged = bytearray(result)
                damaged[index]^=1
                with self.assertRaises(ValueError):
                    boot.checked_script(damaged,True)
            for bad in (body,struct.pack(">II",len(body)-1,0)+body,struct.pack(">II",len(body),1)+body):
                with self.assertRaisesRegex(ValueError,"component table"):
                    boot.retarget(frame(bad))
        with self.assertRaisesRegex(ValueError,"source"):
            boot.checked_script(payload)
