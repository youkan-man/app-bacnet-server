"""Typed operator workflows and configured behavioral objects."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class OperationalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class NamedObject(OperationalModel):
    instance: int = Field(ge=0, le=4194302)
    name: str = Field(min_length=1, max_length=128)


class Transition(OperationalModel):
    time: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?$")
    value: float | int | bool | None


class ScheduleException(OperationalModel):
    date: date
    priority: int = Field(default=1, ge=1, le=16)
    transitions: list[Transition] = Field(default_factory=list, max_length=48)


class ScheduleSpec(NamedObject):
    datatype: Literal["real", "unsigned", "boolean", "binary"] = "real"
    default: float | int | bool = 0.0
    weekly: list[list[Transition]] = Field(default_factory=lambda: [[] for _ in range(7)], min_length=7, max_length=7)
    exceptions: list[ScheduleException] = Field(default_factory=list, max_length=64)
    start: date = date(2020, 1, 1)
    end: date = date(2099, 12, 31)
    targets: list[str] = Field(default_factory=list, max_length=16)
    priority: int = Field(default=15, ge=1, le=16)

    @model_validator(mode="after")
    def coherent(self):
        if self.start > self.end or self.priority == 6:
            raise ValueError("Invalid effective period or reserved priority")
        if len(set((event.date,event.priority) for event in self.exceptions)) != len(self.exceptions):
            raise ValueError("Duplicate exception date and priority")
        for day in [*self.weekly, *(e.transitions for e in self.exceptions)]:
            if len(day)>48:
                raise ValueError("At most 48 transitions per day")
            times=[t.time if len(t.time)==8 else t.time+":00" for t in day]
            if times != sorted(times) or len(times)!=len(set(times)):
                raise ValueError("Schedule times must be unique and increasing")
        values=[self.default]+[t.value for day in self.weekly for t in day]+[t.value for e in self.exceptions for t in e.transitions]
        for value in values:
            if value is None:
                continue
            if self.datatype in {"unsigned","binary"} and (isinstance(value,bool) or value < 0 or value != int(value)):
                raise ValueError("Unsigned/binary values must be nonnegative integers")
            if self.datatype=="binary" and value not in (0,1):
                raise ValueError("Binary values must be 0 or 1")
            if self.datatype=="boolean" and not isinstance(value,bool):
                raise ValueError("Boolean schedule values must be true/false")
        return self


class CalendarSpec(NamedObject):
    dates: list[date] = Field(default_factory=list,max_length=366)
    ranges: list[tuple[date,date]] = Field(default_factory=list,max_length=64)

    @model_validator(mode="after")
    def coherent(self):
        if len(self.dates)!=len(set(self.dates)) or any(first>last for first,last in self.ranges):
            raise ValueError("Duplicate dates or inverted calendar range")
        return self


class FileSpec(NamedObject):
    initial_text: str = Field(default="",max_length=16384)
    read_only: bool = True
    max_bytes: int = Field(default=65536,ge=1,le=1048576)

    @model_validator(mode="after")
    def bounded(self):
        if len(self.initial_text.encode())>self.max_bytes:
            raise ValueError("Initial file exceeds max_bytes")
        return self


class TrendSpec(NamedObject):
    source_object: str = Field(min_length=3,max_length=96)
    source_property: str = Field(default="present-value",min_length=1,max_length=64)
    buffer_size: int = Field(default=1000,ge=1,le=10000)
    mode: Literal["polled","cov","triggered"] = "polled"
    interval_centiseconds: int = Field(default=100,ge=10,le=8640000)
    enabled: bool = True
    stop_when_full: bool = False


class AlarmSpec(NamedObject):
    initial_value: float = 20.0
    low_limit: float = 10.0
    high_limit: float = 30.0
    deadband: float = Field(default=1.0,ge=0)
    time_delay: int = Field(default=0,ge=0,le=3600)
    notification_class: int = Field(default=1,ge=0,le=4194302)
    units: str = Field(default="degrees-celsius",max_length=64)
    ack_required: bool = True

    @model_validator(mode="after")
    def limits(self):
        if self.low_limit>=self.high_limit or self.deadband>=self.high_limit-self.low_limit:
            raise ValueError("Invalid alarm limits or deadband")
        return self


class RemoteObject(OperationalModel):
    address: str = Field(min_length=1,max_length=128)
    object_id: str = Field(min_length=3,max_length=96)


class TrendRead(RemoteObject):
    mode: Literal["position","sequence","time"] = "position"
    first: int = Field(default=1,ge=0,le=4294967295)
    count: int = Field(default=100,ge=-500,le=500)
    date: str | None = None
    time: str | None = None

    @model_validator(mode="after")
    def bounds(self):
        if not self.count or (self.mode=="position" and self.first<1):
            raise ValueError("Nonzero count and 1-based position are required")
        if self.mode=="time" and not(self.date and self.time):
            raise ValueError("Time range requires date and time")
        return self


class FileRead(RemoteObject):
    mode: Literal["stream","record"] = "stream"
    start: int = Field(default=0,ge=0,le=1048576)
    count: int = Field(default=512,ge=1,le=4096)


class FileWrite(RemoteObject):
    start: int = Field(default=0,ge=-1,le=1048576)
    data_hex: str = Field(max_length=8192,pattern=r"^(?:[0-9A-Fa-f]{2})*$")
    confirm: Literal["WRITE"]


class AlarmRead(OperationalModel):
    address: str = Field(min_length=1,max_length=128)
    after: str | None = Field(default=None,max_length=96)


class AlarmAck(RemoteObject):
    state: str = Field(min_length=1,max_length=32)
    timestamp: dict[str,Any]
    source: str = Field(min_length=1,max_length=128)
    process_id: int = Field(default=1,ge=0,le=4294967295)
    confirm: Literal["ACKNOWLEDGE"]


class ScheduleWrite(RemoteObject):
    definition: ScheduleSpec
    confirm: Literal["WRITE"]


class CalendarWrite(RemoteObject):
    definition: CalendarSpec
    confirm: Literal["WRITE"]
