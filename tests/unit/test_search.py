import pytest

from mcpkit.search import KeywordIndex, tokenize

DOCS = [
    ("NY.GDP.PCAP.CD", "GDP per capita (current US$)"),
    ("NY.GDP.MKTP.CD", "GDP (current US$)"),
    ("SP.POP.TOTL", "Population, total"),
    ("SP.DYN.LE00.IN", "Life expectancy at birth, total (years)"),
]


def index() -> KeywordIndex:
    return KeywordIndex(DOCS, [name for _, name in DOCS], [i for i, _ in DOCS])


def test_tokenize_drops_stopwords_and_punctuation():
    assert tokenize("GDP per capita (current US$)") == ["gdp", "capita", "current", "us"]


def test_more_specific_match_ranks_first():
    hits = index().search("gdp per capita")
    assert [h.item[0] for h in hits] == ["NY.GDP.PCAP.CD", "NY.GDP.MKTP.CD"]
    assert hits[0].score > hits[1].score


def test_exact_id_wins():
    assert index().search("SP.POP.TOTL")[0].item[0] == "SP.POP.TOTL"


def test_no_match_is_empty():
    assert index().search("inflation") == []
    assert index().search("of the") == []


def test_length_mismatch_is_an_error():
    with pytest.raises(ValueError):
        KeywordIndex([1, 2], ["a"], ["x", "y"])
