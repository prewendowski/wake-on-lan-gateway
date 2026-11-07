import json


def cases(gateway, target, prefix):
    result = []

    def add(name, changes=None, status="REJECTED", code="INVALID_PAYLOAD", transform=None):
        request = dict(schema_version=1, command_id=f"{prefix}-{name}", gateway_id=gateway,
                       target_id=target, operation="network.wake", args={})
        request.update(changes or {})
        payload = json.dumps(request, separators=(",", ":"))
        if transform:
            payload = transform(payload)
        result.append(dict(name=name, command_id=request["command_id"], payload=payload,
                           status=status, code=code, udp=status == "MAGIC_PACKET_SENT",
                           event_required=name not in ("leading-zero", "oversize")))

    for name in ("valid-1", "valid-2"):
        add(name, status="MAGIC_PACKET_SENT", code="OK")
    add("gateway", {"gateway_id": "wrong"}, code="UNKNOWN_GATEWAY")
    add("target", {"target_id": "wrong"}, code="UNKNOWN_TARGET")
    add("operation", {"operation": "network.stop"}, code="UNKNOWN_OPERATION")
    add("version", {"schema_version": 2}, code="UNSUPPORTED_SCHEMA")
    add("args", {"args": {"x": 1}})
    add("args-array", {"args": []})
    add("duplicate", transform=lambda p: p[:-1] + ',"target_id":"other"}')
    add("unknown", transform=lambda p: p[:-1] + ',"extra":1}')
    add("nested", transform=lambda p: p.replace('"args":{}', '"args":{"x":[}'))
    add("trailing", transform=lambda p: p + "false")
    add("leading-zero", transform=lambda p: p.replace('"schema_version":1', '"schema_version":01'))
    add("missing", transform=lambda p: p.replace(',"operation":"network.wake"', ''), code="INVALID_PAYLOAD")
    add("wildcard", {"target_id": "bad+id"})
    add("boundary", status="MAGIC_PACKET_SENT", code="OK", transform=lambda p: p + " " * (512 - len(p)))
    add("oversize", code="COMMAND_OVERSIZE", transform=lambda p: p + " " * (513 - len(p)))
    add("after", status="MAGIC_PACKET_SENT", code="OK")
    return result
