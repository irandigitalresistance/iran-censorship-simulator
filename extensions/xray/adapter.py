"""Reviewed fixed-peer configuration for the existing synthetic lab only."""
from lab import topology as t
from lab.common import CONTROL

LOCAL = {key: port + 1000 for key, (_, port) in t.TUNNELS.items()}


def stream(server):
    cert = {"certificateFile": str(CONTROL / "relay-cert.pem")}
    if server:
        cert["keyFile"] = str(CONTROL / "relay-key.pem")
        settings = {"certificates": [cert]}
    else:
        settings = {"serverName": t.SITE_NAMES["allowed"], "disableSystemRoot": True,
                    "certificates": [cert | {"usage": "verify"}]}
    return {"security": "tls", "tlsSettings": settings}


def configuration(server, client_ip, secret):
    relay, origin = t.SITE_IPS["allowed"], t.SITE_IPS["restricted"]
    inbound, outbound, rules = [], [], []
    for key, (_, port) in t.TUNNELS.items():
        remote = {"address": relay, "port": port}
        if key in ("vmess", "vless"):
            user = {"id": secret}
            listener = {"clients": [user]}
            if key == "vless":
                listener["decryption"] = "none"
                user = user | {"encryption": "none"}
            peer = {"vnext": [remote | {"users": [user]}]}
        elif key == "trojan":
            listener = {"clients": [{"password": secret}]}
            peer = {"servers": [remote | {"password": secret}]}
        else:
            user = {"method": "aes-128-gcm", "password": secret}
            listener = user | {"network": "tcp"}
            peer = {"servers": [remote | user]}
        entry = {"tag": key, "protocol": key}
        if key in ("vless", "trojan"):
            entry["streamSettings"] = stream(server)
        if server:
            inbound.append(entry | {"listen": relay, "port": port, "settings": listener})
        else:
            inbound.append({"tag": key, "listen": "127.0.0.1", "port": LOCAL[key],
                            "protocol": "dokodemo-door",
                            "settings": {"address": origin, "port": 80, "network": "tcp"}})
            rules.append({"type": "field", "inboundTag": [key], "outboundTag": key})
            outbound.append(entry | {"settings": peer})
    if server:
        # Deny by default, including UDP. Pin the exit even for authenticated peers.
        exit_settings = {"redirect": f"{origin}:80", "finalRules": [
            {"action": "allow", "network": "tcp", "ip": [origin], "port": 80}, {"action": "block"},
        ]}
        outbound = [{"tag": "deny", "protocol": "blackhole"},
                    {"tag": "origin", "protocol": "freedom", "settings": exit_settings}]
        rules.append({"type": "field", "source": [client_ip], "ip": [origin], "port": 80,
                      "network": "tcp", "outboundTag": "origin"})
    return {"log": {"loglevel": "error"}, "inbounds": inbound, "outbounds": outbound,
            "routing": {"rules": rules}}
