"""Age groups and the yearly ageing rule, shared by the sample data and the forecast."""
import numpy as np

AGES = ["0-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39", "40-44", "45-49",
        "50-54", "55-59", "60-64", "65-69", "70-74", "75-79", "80-84", "85+"]
SENIORS = slice(13, 18)


def age_one_year(counts: np.ndarray, deaths: np.ndarray, births: float) -> np.ndarray:
    """Remove deaths, move one fifth of each five-year group up a group, then add births."""
    alive = np.asarray(counts, float) - deaths
    out = alive * .8
    out[-1] = alive[-1]
    out[1:] += alive[:-1] * .2
    out[0] += births
    return out
