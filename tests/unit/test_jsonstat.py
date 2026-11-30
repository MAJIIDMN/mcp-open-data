import pytest

from mcpkit.jsonstat import decode

# Shape of a real Eurostat answer (nama_10_pc, DE+FR, 2022-2025), trimmed to the decoded fields.
NAMA = {
    "version": "2.0",
    "class": "dataset",
    "label": "GDP per capita - annual data",
    "updated": "2026-11-27T23:00:00+0100",
    "id": ["freq", "unit", "na_item", "geo", "time"],
    "size": [1, 1, 1, 2, 4],
    "value": {"0": 48600, "1": 51090, "2": 52530, "3": 54240, "4": 38870, "5": 41340, "6": 42680, "7": 43350},
    "status": {"1": "p", "2": "p", "3": "p", "6": "p", "7": "p"},
    "dimension": {
        "freq": {"label": "Time frequency", "category": {"index": {"A": 0}, "label": {"A": "Annual"}}},
        "unit": {"category": {"index": {"CP_EUR_HAB": 0}}},
        "na_item": {"category": {"index": {"B1GQ": 0}, "label": {"B1GQ": "GDP"}}},
        "geo": {
            "label": "Geopolitical entity",
            "category": {"index": {"DE": 0, "FR": 1}, "label": {"DE": "Germany", "FR": "France"}},
        },
        "time": {"category": {"index": {"2022": 0, "2023": 1, "2024": 2, "2025": 3}}},
    },
}


def test_decodes_row_major_sparse_values_with_status():
    ds = decode(NAMA)
    assert len(ds.observations) == 8
    first, last = ds.observations[0], ds.observations[-1]
    assert first.coords == {"freq": "A", "unit": "CP_EUR_HAB", "na_item": "B1GQ", "geo": "DE", "time": "2022"}
    assert (first.value, first.status) == (48600.0, None)
    assert (last.coords["geo"], last.coords["time"], last.value, last.status) == ("FR", "2025", 43350.0, "p")
    geo = ds.dimensions[3]
    assert geo.labels == {"DE": "Germany", "FR": "France"}
    assert ds.dimensions[1].labels == {"CP_EUR_HAB": "CP_EUR_HAB"}


def test_dense_array_values_and_list_index():
    data = {
        "class": "dataset",
        "id": ["a", "b"],
        "size": [2, 2],
        "value": [1, None, 3, 4],
        "status": "e",
        "dimension": {
            "a": {"category": {"index": ["x", "y"]}},
            "b": {"category": {"index": {"p": 0, "q": 1}}},
        },
    }
    ds = decode(data)
    assert [(o.coords["a"], o.coords["b"], o.value) for o in ds.observations] == [
        ("x", "p", 1.0),
        ("y", "p", 3.0),
        ("y", "q", 4.0),
    ]
    assert {o.status for o in ds.observations} == {"e"}


def test_empty_selection_names_the_empty_dimension():
    data = {**NAMA, "value": {}, "status": {}, "size": [1, 1, 1, 0, 4]}
    data["dimension"] = {**NAMA["dimension"], "geo": {"category": {"index": {}}}}
    ds = decode(data)
    assert ds.is_empty and ds.empty_dimensions() == ["geo"]


def test_rejects_non_datasets_and_size_mismatch():
    with pytest.raises(ValueError, match="Not a JSON-stat"):
        decode({"class": "collection"})
    with pytest.raises(ValueError, match="size"):
        decode({**NAMA, "size": [1, 1, 1, 3, 4]})


def test_upstream_labels_and_flags_are_cleaned():
    data = {
        "class": "dataset",
        "label": "GDP <script>x</script>‮",
        "id": ["geo"],
        "size": [1],
        "dimension": {
            "geo": {"label": "Geo​", "category": {"index": {"DE": 0}, "label": {"DE": "<b>Germany</b>"}}}
        },
        "value": [1.0],
        "status": {"0": "p\u0000"},
    }
    ds = decode(data)
    assert ds.label == "GDP x"
    assert ds.dimensions[0].label == "Geo"
    assert ds.dimensions[0].labels == {"DE": "Germany"}
    assert ds.observations[0].status == "p"
