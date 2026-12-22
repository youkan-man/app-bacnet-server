"""BACpypes values to bounded, stable JSON used at the application boundary."""
import math
from typing import Any

from bacpypes3.constructeddata import Sequence, AnyAtomic, Any as BACnetAny
from bacpypes3.json.util import taglist_to_json_list
from bacpypes3.primitivedata import (
    Null, ObjectIdentifier, Enumerated, Date, Time, BitString, attr_to_asn1,
)


def json_value(value: Any, depth: int = 0) -> Any:
    if depth > 16:
        raise ValueError("BACnet value nesting exceeds 16")
    if isinstance(value, Null) or value is None:
        return None
    if isinstance(value, (ObjectIdentifier, Enumerated, Date, Time)):
        return str(value)
    if isinstance(value, AnyAtomic):
        return json_value(value.get_value(),depth+1)
    if isinstance(value, BACnetAny):
        return json_value(taglist_to_json_list(value.tagList),depth+1)
    if isinstance(value, Sequence):
        return {(value._element_names.get(name) or attr_to_asn1(name)):
                json_value(getattr(value,name),depth+1)
                for name in value._elements if getattr(value,name) is not None}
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
