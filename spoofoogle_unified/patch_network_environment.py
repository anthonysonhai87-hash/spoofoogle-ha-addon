#!/usr/bin/env python3
"""Apply the LAN peer-resolution fallback patch to upstream Spoofoogle."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text(encoding="utf-8")
old = """def resolve_peer(c,address):
    \"\"\"Explicit L2 identity query on the configured LAN; requires the worker's raw-socket capability.\"\"\"
    from scapy.all import Ether,ARP,srp,get_if_hwaddr
    ip=ipaddress.IPv4Address(address);subnet=ipaddress.ip_network(c['subnet'])
    if ip not in subnet or ip in (subnet.network_address,subnet.broadcast_address) or str(ip)==c['local_ip']:raise ValueError('Unsafe peer address')
    source_mac=get_if_hwaddr(c['interface'])
    answered,_=srp(Ether(src=source_mac,dst='ff:ff:ff:ff:ff:ff')/ARP(psrc=c['local_ip'],hwsrc=source_mac,pdst=str(ip)),iface=c['interface'],timeout=2,retry=0,verbose=False)
    values={str(reply.hwsrc).lower() for _,reply in answered if reply.psrc==str(ip)}
    if len(values)!=1:raise ValueError('LAN peer identity could not be resolved')
    return mac(values.pop())
"""
new = """def resolve_peer(c,address):
    \"\"\"Explicit L2 identity query on the configured LAN; requires the worker's raw-socket capability.\"\"\"
    from scapy.all import Ether,ARP,srp,get_if_hwaddr
    ip=ipaddress.IPv4Address(address);subnet=ipaddress.ip_network(c['subnet'])
    if ip not in subnet or ip in (subnet.network_address,subnet.broadcast_address) or str(ip)==c['local_ip']:raise ValueError('Unsafe peer address')
    source_mac=get_if_hwaddr(c['interface'])
    answered,_=srp(Ether(src=source_mac,dst='ff:ff:ff:ff:ff:ff')/ARP(psrc=c['local_ip'],hwsrc=source_mac,pdst=str(ip)),iface=c['interface'],timeout=2,retry=3,verbose=False)
    values={str(reply.hwsrc).lower() for _,reply in answered if reply.psrc==str(ip)}
    if not values:
        res=subprocess.run(['ip','-j','neigh','show','to',str(ip),'dev',c['interface']],capture_output=True,text=True,timeout=3)
        if res.returncode==0:
            entries=json.loads(res.stdout or '[]')
            values={e.get('lladdr','').lower() for e in entries if e.get('dst')==str(ip) and e.get('lladdr')}
    if len(values)!=1:raise ValueError('LAN peer identity could not be resolved')
    return mac(values.pop())
"""
if old not in source:
    raise SystemExit("Expected upstream resolve_peer() block was not found; refusing to build with an unverified patch.")
path.write_text(source.replace(old, new, 1), encoding="utf-8")
print("Patched resolve_peer(): ARP retry=3 plus ip-neigh fallback.")
