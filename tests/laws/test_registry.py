"""The law registry (laws/registry.py)."""
import importlib
from pathlib import Path

from laws import registry

ROOT = Path(__file__).resolve().parents[2]


def test_every_switch_is_off_by_default():
    for law in registry.LAWS:
        assert registry.is_off(law.default), law.name
    assert registry.defaults() == {law.switch: law.default for law in registry.LAWS}


def test_records_are_complete_and_point_at_real_files():
    names = [law.name for law in registry.LAWS]
    switches = [law.switch for law in registry.LAWS]
    assert len(set(names)) == len(names) and len(set(switches)) == len(switches)
    for law in registry.LAWS:
        assert law.stage and set(law.stage) <= set(registry.STAGES), law.name
        assert law.reads and law.writes and law.cost and law.paper and law.gpu_item
        assert law.title and law.hint and len(law.hint) <= 100 and "\n" not in law.hint, law.name
        assert (ROOT / law.test).is_file(), law.test
        assert (ROOT / "laws" / f"{law.module}.py").is_file(), law.module
    assert registry.get("ring_time").module == "ring_time"
    assert registry.get("plastic flow").switch == "plastic"


def test_registry_imports_no_law_module():
    source = (ROOT / "laws" / "registry.py").read_text()
    for law in registry.LAWS:
        assert f"import {law.module}" not in source and f".{law.module} import" not in source
    importlib.import_module("laws.registry")
