def analyze(data, descending=True):
    return data.assign(rank=data["value"].rank(method="min", ascending=not descending))
