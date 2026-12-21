"""BACpypes values to bounded, stable JSON used at the application boundary."""
import math
from typing import Any

from bacpypes3.constructeddata import Sequence
from bacpypes3.json import sequence_to_json
from bacpypes3.primitivedata import (
    Null, ObjectIdentifier, Enumerated, Date, Time, BitString,
)


def json_value(value: Any, depth: int = 0) -> Any:
    if depth > 16:
        raise ValueError("BACnet value nesting exceeds 16")
    if isinstance(value, Null) or value is None:
        return None
    if isinstance(value, (ObjectIdentifier, Enumerated, Date, Time)):
        return str(value)
    if isinstance(value, Sequence):
        return json_value(sequence_to_json(value), depth + 1)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(k): json_value(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, BitString)):
        if len(value) > 10000:
            raise ValueError("BACnet value exceeds 10000 elements")
        return [json_value(v, depth + 1) for v in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            return {"non_finite": str(value)}
        return float(value)
    if isinstance(value, (str, int, bool)):
        return value
    return str(value)
