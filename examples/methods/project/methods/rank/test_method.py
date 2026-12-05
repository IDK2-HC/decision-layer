import pandas as pd

from .method import analyze


def test_equal_values_share_a_rank():
    data = pd.DataFrame({"group": ["A", "B", "C"], "value": [5, 7, 7]})
    assert analyze(data)["rank"].tolist() == [3, 1, 1]
