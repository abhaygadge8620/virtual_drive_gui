from dataclasses import dataclass, asdict
import ctypes
import ipaddress
import os
import socket
import psutil


@dataclass(frozen=True)
class Adapter:
    name: str
    ipv4: str
    netmask: str
    index: int
    is_up: bool
    description: str = ""

    @property
    def loopback(self):
        return ipaddress.IPv4Address(self.ipv4).is_loopback

    @property
    def virtual(self):
        label = f"{self.name} {self.description}".lower()
        # Linux/WSL software interfaces are recognised by name prefix only, so a
        # physical NIC such as "wlo1" or "eno1" is never treated as virtual.
        linux_virtual = os.name != "nt" and self.name.lower().startswith(
            ("veth", "dummy", "docker", "virbr", "br-", "vnet", "tun", "tap"))
        return self.loopback or linux_virtual or any(word in label for word in ("virtual", "vethernet", "hyper-v", "loopback", "vmware", "virtualbox", "tap-", "wintun"))


def _windows_metadata():
    if os.name != "nt":
        return {}
    from ctypes import wintypes as w
    class Addresses(ctypes.Structure):
        pass
    ptr = ctypes.POINTER(Addresses)
    Addresses._fields_ = [
        ("Length", w.ULONG), ("IfIndex", w.DWORD), ("Next", ptr), ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.c_void_p), ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p), ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", w.LPWSTR), ("Description", w.LPWSTR), ("FriendlyName", w.LPWSTR),
        ("PhysicalAddress", ctypes.c_ubyte * 8), ("PhysicalAddressLength", w.ULONG),
        ("Flags", w.ULONG), ("Mtu", w.ULONG), ("IfType", w.ULONG), ("OperStatus", ctypes.c_int),
    ]
    get = ctypes.WinDLL("iphlpapi").GetAdaptersAddresses
    get.argtypes = [w.ULONG, w.ULONG, ctypes.c_void_p, ptr, ctypes.POINTER(w.ULONG)]
    get.restype = w.ULONG
    size = w.ULONG(15000)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        head = ctypes.cast(buffer, ptr)
        result = get(socket.AF_INET, 0x10, None, head, ctypes.byref(size))
        if result == 111:  # ERROR_BUFFER_OVERFLOW: resize, never dereference.
            continue
        if result != 0:
            return {}
        metadata = {}
        current = head
        while current:
            value = current.contents
            metadata[value.FriendlyName or ""] = (value.IfIndex, value.Description or "", value.OperStatus == 1)
            current = value.Next
        return metadata
    return {}


def discover_adapters() -> list[Adapter]:
    metadata = _windows_metadata()
    stats = psutil.net_if_stats()
    result = []
    for name, addresses in psutil.net_if_addrs().items():
        index, description, is_up = metadata.get(name, (0, "", bool(stats.get(name) and stats[name].isup)))
        if not index:
            try:
                index = socket.if_nametoindex(name)
            except OSError:
                pass
        for address in addresses:
            if address.family == socket.AF_INET:
                result.append(Adapter(name, address.address, address.netmask or "", index, is_up, description))
    if not any(a.ipv4 == "127.0.0.1" for a in result):
        result.append(Adapter("Loopback", "127.0.0.1", "255.0.0.0", 1, True, "Local software loopback"))
    return sorted(result, key=lambda a: (not a.loopback, not a.virtual, a.name, a.ipv4))


def validate_bind(ip: str, adapter_name: str = "") -> Adapter:
    matches = [a for a in discover_adapters() if a.ipv4 == ip and (not adapter_name or a.name == adapter_name)]
    if not matches:
        raise ValueError(f"Bind address {ip} is not assigned to the selected local adapter")
    adapter = matches[0]
    if not adapter.is_up:
        raise ValueError(f"Adapter {adapter.name} is down")
    if not adapter.virtual:
        raise ValueError("Select loopback or an identifiable virtual adapter for this SIL simulator")
    return adapter


if __name__ == "__main__":
    import json
    print(json.dumps([asdict(a) | {"virtual": a.virtual} for a in discover_adapters()], indent=2))
