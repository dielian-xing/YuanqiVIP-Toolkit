#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
元气桌面(联想版 kdesk) VIP 破解核心模块 —— 动态定位版
纯标准库实现：不再硬编码函数地址，每次都对目标 DLL 现场解析 PE + 用
「日志字符串引用回溯」定位 4 个 VIP 判定函数，软件自动更新换了地址也能自适应。

定位原理：
  KVip SDK 在函数体内会 push 一个日志字符串(如 "v3sdk::KV3SdkCoreImpl::IsVip")。
  步骤：
    1) 在 .rdata 中找到该 UTF-16LE 字符串的虚拟地址 sva
    2) 在 .text 中搜索对小端 <sva> 的 4 字节引用，得到引用点 ref
    3) 从 ref 往回回溯，找最近的函数序言 55 8B EC（前面是 CC/C3 为佳）
    4) 从函数起点反汇编收集 ret N，取该 ret 的立即数作为调用约定栈字节数
  补丁：函数开头写 mov eax,1; ret N  (B8 01 00 00 00 C2 N 00)
"""
import struct

IMAGE_BASE_EXPECT = 0x10000000

# 目标函数名 -> (日志字符串, 兜底地址/retN —— 仅当动态定位失败时使用旧版已知值)
TARGETS = {
    "IsVip":                    ("v3sdk::KV3SdkCoreImpl::IsVip",                     (0x100160E0, 4)),
    "IsVipByCache":             ("v3sdk::KV3SdkCoreImpl::IsVipByCache",              (0x10016470, 4)),
    "IsUserHasPermission":      ("v3sdk::KV3SdkCoreImpl::IsUserHasPermission",       (0x100136F0, 0xC)),
    "IsUserHasPermissionByCache":("v3sdk::KV3SdkCoreImpl::IsUserHasPermissionByCache",(0x10013AA0, 8)),
}

PROLOGUE = b"\x55\x8B\xEC"  # push ebp; mov ebp,esp


def parse_pe(data):
    if data[:2] != b"MZ":
        raise ValueError("不是有效的 PE 文件")
    e = struct.unpack_from("<I", data, 0x3C)[0]
    if data[e:e + 2] != b"PE":
        raise ValueError("PE 签名缺失")
    nsec = struct.unpack_from("<H", data, e + 6)[0]
    size_opt = struct.unpack_from("<H", data, e + 20)[0]
    opt = e + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    if magic == 0x20B:  # PE32+
        image_base = struct.unpack_from("<Q", data, opt + 24)[0]
    else:
        image_base = struct.unpack_from("<I", data, opt + 28)[0]
    sec_start = opt + size_opt
    secs = []
    for i in range(nsec):
        sh = sec_start + i * 40
        name = data[sh:sh + 8].split(b"\x00")[0].decode("latin1", "ignore")
        vsize = struct.unpack_from("<I", data, sh + 8)[0]
        vaddr = struct.unpack_from("<I", data, sh + 12)[0]
        rawsize = struct.unpack_from("<I", data, sh + 16)[0]
        raw = struct.unpack_from("<I", data, sh + 20)[0]
        secs.append({"name": name, "vaddr": vaddr, "vsize": vsize,
                     "raw": raw, "rawsize": rawsize})
    return image_base, secs


def va_to_off(va, image_base, secs):
    rva = va - image_base
    for s in secs:
        if s["vaddr"] <= rva < s["vaddr"] + s["vsize"]:
            off = s["raw"] + (rva - s["vaddr"])
            if off < len(secs and b"") + 0 or True:
                return off
    return None


def _off_to_va(off, image_base, secs):
    for s in secs:
        if s["raw"] <= off < s["raw"] + s["rawsize"]:
            return image_base + s["vaddr"] + (off - s["raw"])
    return None


def _find_utf16(data, s):
    """返回字符串所有出现的文件偏移"""
    b = s.encode("utf-16-le")
    res, start = [], 0
    while True:
        i = data.find(b, start)
        if i < 0:
            break
        # 要求结尾是 UTF-16 空终止
        if data[i + len(b):i + len(b) + 2] == b"\x00\x00":
            res.append(i)
        start = i + 2
    return res


def _backtrack_func_start(code, ref_off, maxback=0x2000):
    """从引用点往回找最近的函数序言 55 8B EC；优先前面是 CC/C3 的（函数边界）"""
    lo = max(0, ref_off - maxback)
    cand = None
    i = ref_off
    while i > lo:
        i -= 1
        if code[i:i + 3] == PROLOGUE:
            if i > 0 and code[i - 1] in (0xCC, 0xC3):
                return i
            if cand is None:
                cand = i
    return cand


def locate_functions(data, cache=None):
    """
    返回 (locations, image_base, secs)
    locations: {name: {"va":int, "off":int, "retn":int, "prologue":bytes}}

    重要：动态定位依赖函数体内的日志字符串引用。一旦函数被补丁(开头变成
    mov eax,1;ret)，引用消失、定位会漂移到错误地址。因此调用方必须用「未破解
    的参考文件(.orig)」来定位，再对目标 DLL 的相同文件偏移做校验/补丁。
    cache: 可选 dict，用于缓存同一份 data 的定位结果。
    """
    if cache is not None and id(data) in cache:
        return cache[id(data)]
    result = _locate_functions_impl(data)
    if cache is not None:
        cache[id(data)] = result
    return result


def _locate_functions_impl(data):
    image_base, secs = parse_pe(data)
    text = next((s for s in secs if ".text" in s["name"]), None)
    if text is None:
        raise ValueError("未找到 .text 节")
    code = data[text["raw"]:text["raw"] + text["rawsize"]]
    text_va = image_base + text["vaddr"]
    locations = {}
    for name, (logstr, fallback) in TARGETS.items():
        _, fixed_retn = fallback  # 调用约定(stdcall 栈字节数)跨版本不变
        best = None
        for soff in _find_utf16(data, logstr):
            sva = _off_to_va(soff, image_base, secs)
            if sva is None:
                continue
            pat = struct.pack("<I", sva)
            st = 0
            while True:
                j = code.find(pat, st)
                if j < 0:
                    break
                st = j + 1
                fs = _backtrack_func_start(code, j)
                if fs is None:
                    continue
                # 强校验：回溯到的函数起点必须是标准序言，且前面是 CC/C3 边界
                if code[fs:fs + 3] != PROLOGUE:
                    continue
                if fs > 0 and code[fs - 1] not in (0xCC, 0xC3):
                    continue
                cand = {"va": text_va + fs, "off": text["raw"] + fs,
                        "retn": fixed_retn}
                # 选择回溯距离最短（最贴近引用）的候选
                rel = j - fs
                if best is None or rel < best[0]:
                    best = (rel, cand)
        if best is None:
            # 兜底：旧版已知地址（版本若大改，序言校验会由 patch() 拦截）
            va, retn = fallback
            off = va_to_off(va, image_base, secs)
            locations[name] = {"va": va, "off": off, "retn": retn,
                               "fallback": True}
        else:
            locations[name] = best[1]
    return locations, image_base, secs


def make_patch(retn):
    return b"\xB8\x01\x00\x00\x00\xC2" + struct.pack("<H", retn)


def is_patched(data, locations=None):
    """返回 (是否全部已破解, 明细dict)"""
    if locations is None:
        locations, _, _ = locate_functions(data)
    detail = {}
    all_ok = True
    for name, loc in locations.items():
        off = loc["off"]
        if off is None:
            detail[name] = False
            all_ok = False
            continue
        want = make_patch(loc["retn"])
        cur = bytes(data[off:off + len(want)])
        ok = cur == want
        detail[name] = ok
        if not ok:
            all_ok = False
    return all_ok, detail


def patch(data, locations=None):
    """
    就地补丁 bytearray/bytes。
    返回 (新data_bytes, applied列表)。若任一函数序言不符则抛 ValueError。
    """
    buf = bytearray(data)
    if locations is None:
        locations, _, _ = locate_functions(data)
    applied = []
    errors = []
    for name, loc in locations.items():
        off = loc["off"]
        if off is None:
            errors.append("%s:VA未映射" % name)
            continue
        want = make_patch(loc["retn"])
        cur = bytes(buf[off:off + len(want)])
        if cur == want:
            continue  # 已破解，跳过
        pre = bytes(buf[off:off + 3])
        if pre != PROLOGUE:
            errors.append("%s@0x%X:序言不符(%s)" % (name, loc["va"], pre.hex()))
            continue
        buf[off:off + len(want)] = want
        applied.append(name)
    if errors:
        raise ValueError("; ".join(errors))
    return bytes(buf), applied
