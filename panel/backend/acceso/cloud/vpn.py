"""IP de la interfaz de la VPN (WireGuard) del panel. Nunca lanza ni registra nada."""
import fcntl
import socket
import struct
from typing import Optional

SIOCGIFADDR = 0x8915


def vpn_ip(interface: str = "wg0") -> Optional[str]:
    """IPv4 de la interfaz, o None si no existe, está caída o no se puede leer."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            packed = struct.pack("256s", interface[:15].encode())
            result = fcntl.ioctl(sock.fileno(), SIOCGIFADDR, packed)
            return socket.inet_ntoa(result[20:24])
        finally:
            sock.close()
    except (OSError, ValueError, struct.error):
        return None
