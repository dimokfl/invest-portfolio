"""Windows per-socket IPv4 route for the explicitly selected bank interface."""
import ctypes as c
from dataclasses import dataclass
from ipaddress import IPv4Address
import socket
import struct


IP_UNICAST_IF = 31
HARDWARE_INTERFACE = 1
INTERFACE_UP = 1
PREFERRED_ADDRESS = 4


class InterfaceRow(c.Structure):
    # MIB_IF_ROW2 from netioapi.h.
    _fields_ = [
        ('luid', c.c_uint64), ('index', c.c_uint32), ('guid', c.c_ubyte * 16),
        ('alias', c.c_wchar * 257), ('description', c.c_wchar * 257),
        ('mac_length', c.c_uint32), ('mac', c.c_ubyte * 32), ('permanent_mac', c.c_ubyte * 32),
        ('mtu', c.c_uint32), ('kind', c.c_uint32), ('tunnel', c.c_uint32),
        ('media', c.c_uint32), ('physical_media', c.c_uint32), ('access', c.c_uint32),
        ('direction', c.c_uint32), ('flags', c.c_ubyte), ('oper_status', c.c_uint32),
        ('admin_status', c.c_uint32), ('media_state', c.c_uint32),
        ('network_guid', c.c_ubyte * 16), ('connection_type', c.c_uint32),
        ('link_speeds_and_counters', c.c_uint64 * 20),
    ]


class UnicastRow(c.Structure):
    # MIB_UNICASTIPADDRESS_ROW, with the IPv4 arm of SOCKADDR_INET.
    _fields_ = [
        ('family', c.c_uint16), ('port', c.c_uint16), ('ipv4', c.c_ubyte * 4),
        ('address_padding', c.c_uint32 * 5), ('luid', c.c_uint64), ('index', c.c_uint32),
        ('prefix_origin', c.c_uint32), ('suffix_origin', c.c_uint32),
        ('valid_lifetime', c.c_uint32), ('preferred_lifetime', c.c_uint32),
        ('prefix_length', c.c_ubyte), ('skip_as_source', c.c_ubyte), ('dad_state', c.c_uint32),
        ('scope_id', c.c_uint32), ('created', c.c_int64),
    ]


@dataclass(frozen=True)
class DirectRoute:
    index: int
    ipv4: str

    def __post_init__(self):
        ip = IPv4Address(self.ipv4)
        if (not 0 < self.index < 2**32 or ip.is_unspecified or ip.is_multicast
                or ip.is_loopback or ip.is_link_local or ip.is_reserved):
            raise ValueError('Invalid direct bank interface or source IPv4')

    def validate(self):
        iphlp = c.WinDLL('iphlpapi.dll', winmode=0x800)  # System32 only
        get_interface = iphlp.GetIfEntry2
        get_interface.argtypes = [c.POINTER(InterfaceRow)]
        get_interface.restype = c.c_uint32
        interface = InterfaceRow(index=self.index)
        if (get_interface(c.byref(interface)) or interface.index != self.index
                or not interface.flags & HARDWARE_INTERFACE or interface.oper_status != INTERFACE_UP
                or interface.kind not in (6, 71) or interface.tunnel):
            raise OSError('Direct bank interface is not an active physical Ethernet or Wi-Fi adapter')

        get_unicast = iphlp.GetUnicastIpAddressEntry
        get_unicast.argtypes = [c.POINTER(UnicastRow)]
        get_unicast.restype = c.c_uint32
        address = UnicastRow(family=socket.AF_INET, index=self.index)
        address.ipv4[:] = IPv4Address(self.ipv4).packed
        if (get_unicast(c.byref(address)) or address.index != self.index
                or address.luid != interface.luid or address.dad_state != PREFERRED_ADDRESS
                or address.skip_as_source):
            raise OSError('Direct bank IPv4 is not a preferred source on the selected adapter')

    def connect(self, destination, timeout, source_address=None, *, host):
        if destination != (host, 443) or source_address is not None:
            raise OSError('Direct route is restricted to the official bank HTTPS endpoint')
        self.validate()
        address = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4]
        if not IPv4Address(address[0]).is_global:
            raise OSError('Bank DNS did not return a public IPv4 address')
        raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            raw.settimeout(timeout)
            raw.setsockopt(socket.IPPROTO_IP, IP_UNICAST_IF, struct.pack('!I', self.index))
            if raw.getsockopt(socket.IPPROTO_IP, IP_UNICAST_IF) != self.index:
                raise OSError('Windows did not accept the selected bank interface')
            raw.bind((self.ipv4, 0))
            raw.connect(address)
            if (raw.getsockname()[0] != self.ipv4
                    or raw.getsockopt(socket.IPPROTO_IP, IP_UNICAST_IF) != self.index):
                raise OSError('Bank connection did not use the selected source and interface')
            return raw
        except BaseException:
            raw.close()
            raise
