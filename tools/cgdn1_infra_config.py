"""Normalize the documented external infrastructure profile before starting any collector."""


def collector_config(data, name):
    if "modules" not in data:
        return data
    modules = data["modules"]
    if (type(data.get("enabled")) is not bool or type(modules) is not dict
            or any(k not in {"transmission", "nas", "backup", "network"} or type(v) is not bool
                   for k,v in modules.items())):
        raise ValueError("invalid infrastructure module selection")
    settings = data.get("collectors", {}).get(name, {})
    if type(settings) is not dict:
        raise ValueError("invalid collector configuration")
    enabled = data["enabled"] and modules.get(name, False)
    config = dict(settings, enabled=enabled, broker=data.get("broker"), broker_port=data.get("port", 1883),
                  mqtt_username=data.get("username"), mqtt_password=data.get("password"))
    if name == "network":
        config.setdefault("targets", data.get("targets", []))
    if not enabled and name == "transmission":
        for field in ("rpc_host", "rpc_port", "rpc_path", "rpc_username", "rpc_password"):
            config.setdefault(field, None)
    return config
