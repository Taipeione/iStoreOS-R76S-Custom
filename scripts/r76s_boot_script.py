"""Validate single-component U-Boot legacy scripts before and after GPT retargeting."""
import hashlib
import struct
import zlib

# Pinned OpenWrt target/linux/rockchip/image/default.bootscript
SOURCE_SHA256 = "f68508dfe4e4e25feb1835692b1c8db0da3df6763e9ccfc021c2e8b8237ca499"
ROOT = b"part uuid ${devtype} ${devnum}:2 uuid"
LOAD = b"load ${devtype} ${devnum}:1 ${kernel_addr_r} kernel.img"
GPT_ROOT = ROOT.replace(b":2 ", b":8 ")
GPT_LOAD = LOAD.replace(b":1 ", b":6 ")


def decode(payload):
    if len(payload) < 73:
        raise ValueError("short boot.scr")
    magic, checksum, _, size, _, _, crc, _, _, kind, comp = struct.unpack_from(">7I4B",payload)
    header = payload[:4]+bytes(4)+payload[8:64]
    data = payload[64:]
    if magic != 0x27051956 or kind != 6 or comp != 0 or zlib.crc32(header) != checksum:
        raise ValueError("invalid boot.scr header")
    if size != len(data) or zlib.crc32(data) != crc:
        raise ValueError("invalid boot.scr payload")
    # U-Boot image_locate_script reads a terminated array of big-endian lengths.
    if struct.unpack_from(">II",data) != (len(data)-8,0):
        raise ValueError("invalid boot.scr component table")
    return data[8:]


def checked_script(payload,gpt=False):
    script = decode(payload)
    original = script
    if gpt:
        if script.count(GPT_ROOT)!=1 or script.count(GPT_LOAD)!=1:
            raise ValueError("missing GPT boot commands")
        original = script.replace(GPT_ROOT,ROOT).replace(GPT_LOAD,LOAD)
    if hashlib.sha256(original).hexdigest()!=SOURCE_SHA256:
        raise ValueError("unexpected boot script source")
    return script


def retarget(payload):
    source = checked_script(payload)
    script = source.replace(ROOT,GPT_ROOT).replace(LOAD,GPT_LOAD)
    data = struct.pack(">II",len(script),0)+script
    header = bytearray(payload[:64])
    struct.pack_into(">I",header,4,0)
    struct.pack_into(">I",header,12,len(data))
    struct.pack_into(">I",header,24,zlib.crc32(data))
    struct.pack_into(">I",header,4,zlib.crc32(header))
    result = bytes(header)+data
    checked_script(result,gpt=True)
    return result
