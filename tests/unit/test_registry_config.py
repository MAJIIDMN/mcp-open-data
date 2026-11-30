import pytest
from pydantic import BaseModel

from mcpkit.config import HttpConfig, deep_merge, load_config
from mcpkit.registry import Registry, Spec


class Params(BaseModel):
    size: int = 1


def make_registry() -> Registry:
    reg: Registry = Registry("widget")

    @reg.register("box", params=Params)
    def _box(params: Params, color: str = "red"):
        return (params.size, color)

    return reg


def test_registry_builds_from_spec_and_passes_deps():
    reg = make_registry()
    assert reg.create({"impl": "box", "size": 3}, color="blue") == (3, "blue")
    assert reg.create("box") == (1, "red")


def test_registry_rejects_unknown_impl_and_params():
    reg = make_registry()
    with pytest.raises(KeyError, match="Available: box"):
        reg.create("nope")
    with pytest.raises(ValueError, match="unknown params"):
        reg.create(Spec(impl="box", colour="x"))
    with pytest.raises(ValueError, match="already registered"):
        reg.register("box")(lambda p: p)


def test_extends_deep_merges(tmp_path):
    (tmp_path / "base.yaml").write_text("name: base\nhttp: {timeout: 5, max_attempts: 2}\n")
    (tmp_path / "child.yaml").write_text("extends: base.yaml\nhttp: {timeout: 9}\n")
    config = load_config(tmp_path / "child.yaml")
    assert (config.name, config.http.timeout, config.http.max_attempts) == ("base", 9, 2)
    assert deep_merge({"a": {"b": 1}}, {"a": {"c": 2}}) == {"a": {"b": 1, "c": 2}}


def test_extends_cycle_is_an_error(tmp_path):
    (tmp_path / "a.yaml").write_text("extends: b.yaml\n")
    (tmp_path / "b.yaml").write_text("extends: a.yaml\n")
    with pytest.raises(ValueError, match="cycle"):
        load_config(tmp_path / "a.yaml")


def test_bad_plugin_is_reported(tmp_path):
    (tmp_path / "c.yaml").write_text("plugins: [not_a_module_xyz]\n")
    with pytest.raises(ValueError, match="Cannot import plugin"):
        load_config(tmp_path / "c.yaml")


def test_cache_dir_resolution(monkeypatch, tmp_path):
    monkeypatch.setenv("MCPKIT_CACHE_DIR", str(tmp_path))
    assert HttpConfig().resolved_cache_dir() == tmp_path
    assert HttpConfig(cache=False).resolved_cache_dir() is None
    assert HttpConfig(fixtures_dir="x").resolved_cache_dir() is None
