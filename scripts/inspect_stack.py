"""Print non-sensitive upstream API contracts used by this application."""
import inspect
from importlib.metadata import version
from bacpypes3.app import Application
from bacpypes3.local import local_vendor_info
from bacpypes3.apdu import confirmed_request_types, unconfirmed_request_types
from bacpypes3.json import json_to_sequence, sequence_to_json
print("bacpypes3", version("bacpypes3"))
for name in ["who_is", "who_has", "read_property", "write_property", "read_property_multiple",
             "write_property_multiple", "read_range", "change_of_value", "request", "close"]:
    fn = getattr(Application, name, None)
    print(name, inspect.signature(fn) if fn else "ABSENT")
print("confirmed", [(i,c.__name__) for i,c in confirmed_request_types.items()])
print("unconfirmed", [(i,c.__name__) for i,c in unconfirmed_request_types.items()])
print("local_objects", [(i,c.__name__,c.__module__) for i,c in local_vendor_info.registered_object_classes.items()])
print("json_to_sequence", inspect.signature(json_to_sequence))
print("sequence_to_json", inspect.signature(sequence_to_json))
