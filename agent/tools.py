"""Tools read the data pack. Exact facts come from here, never from the model.

The data files live in data/. Paths are built from this file's location so they work
the same on your laptop and on Vercel.
"""
import csv
from functools import lru_cache

from langchain_core.tools import tool

from agent.data_access import default_data_dir


@lru_cache(maxsize=1)
def _batches() -> dict:
    """Batch master joined to the SKU master. Codes are cleaned so lookups do not miss."""
    data_dir = default_data_dir()
    with open(data_dir / "sku_master.csv", newline="") as f:
        skus = {r["sku_code"].strip().upper(): r for r in csv.DictReader(f)}
    with open(data_dir / "batch_master.csv", newline="") as f:
        out = {}
        for r in csv.DictReader(f):
            code = r["sku_code"].strip().upper()
            out[r["batch_no"].strip().upper()] = {**skus.get(code, {}), **r, "sku_code": code}
        return out


def batch_record(batch_no: str) -> dict:
    """Plain function: easy to test without a model."""
    row = _batches().get(batch_no.strip().upper())
    if row is None:
        return {"found": False, "batch_no": batch_no, "reason": "No such batch in the batch master"}
    return {"found": True, **row}


@tool
def lookup_batch(batch_no: str) -> dict:
    """Look up one batch in the batch master. Returns the SKU, product, manufacturing date,
    and expiry date, or found=False if the batch does not exist.
    Use it whenever a question mentions a batch number."""
    return batch_record(batch_no)


TOOLS = [lookup_batch]
