"""Compose files must parse without duplicate keys and keep the capability policy."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = [ROOT / "docker-compose.yml", *sorted((ROOT / "docker").glob("compose*.yml"))]


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys instead of silently keeping the last."""


def _construct_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate key {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)


def test_compose_files_have_no_duplicate_keys():
    for path in COMPOSE_FILES:
        with path.open(encoding="utf-8") as fh:
            # A duplicate cap_add used to make the host-network file lose its
            # privilege-drop capabilities entirely.
            yaml.load(fh, Loader=_UniqueKeyLoader)  # noqa: S506 - SafeLoader subclass


def test_host_network_keeps_privilege_drop_and_net_admin():
    data = yaml.safe_load((ROOT / "docker/compose.host-network.yml").read_text(encoding="utf-8"))
    caps = set(data["services"]["cleanplex"]["cap_add"])
    assert "NET_ADMIN" in caps
    assert {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"} <= caps


def test_every_service_is_hardened():
    dangerous = {"SYS_ADMIN", "NET_RAW", "SYS_PTRACE", "SYS_MODULE", "DAC_READ_SEARCH"}
    # The GPU file is an overlay: it intentionally only changes image/devices and
    # inherits the hardening from the base compose file it is combined with.
    standalone = [path for path in COMPOSE_FILES if path.name != "compose.gpu.yml"]
    for path in standalone:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, service in data["services"].items():
            assert service.get("read_only") is True, f"{path.name}:{name} is writable"
            assert service.get("security_opt") == ["no-new-privileges:true"], f"{path.name}:{name}"
            assert service.get("cap_drop") == ["ALL"], f"{path.name}:{name} keeps caps"
            assert not (set(service.get("cap_add", [])) & dangerous), f"{path.name}:{name} adds {dangerous}"
