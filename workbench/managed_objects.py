"""Behavioral objects: schedules, calendars, persistent files/trends and alarms.

All storage keys are object identifiers. No BACnet file request can choose a
filesystem path. LogBuffer records are encoded by the actual BACnet codec.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
import json

from bacpypes3.local.object import Object as LocalObject
from bacpypes3.object import CalendarObject as StandardCalendar, NotificationClassObject
from bacpypes3.local.file import FileObject
from bacpypes3.local.schedule import ScheduleObject, date_in_calendar_entry
from bacpypes3.local.trendlog import TrendLogObject
from bacpypes3.local.logbuffer import LogBuffer, SQLiteLogBuffer
from bacpypes3.local.analog import AnalogValueObjectIR
from bacpypes3.basetypes import (
    CalendarEntry, DateRange, DailySchedule, TimeValue, SpecialEvent, SpecialEventPeriod,
    DeviceObjectPropertyReference, DateTime, TimeStamp, BinaryPV,
)
from bacpypes3.primitivedata import Real, Unsigned, Boolean, Null, Date, Time, ObjectIdentifier, ObjectType
from bacpypes3.errors import ExecutionError

from .operational_models import ScheduleSpec, CalendarSpec


def prepare_storage(store):
    with store._lock:
        store.db.executescript("""
          CREATE TABLE IF NOT EXISTS file_data (object_id TEXT PRIMARY KEY, data BLOB NOT NULL);
          CREATE TABLE IF NOT EXISTS trend_records (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, object_id TEXT NOT NULL, record BLOB NOT NULL);
          CREATE INDEX IF NOT EXISTS trend_records_object ON trend_records(object_id,seq);
          CREATE TABLE IF NOT EXISTS trend_state (object_id TEXT PRIMARY KEY, state TEXT NOT NULL);
        """)


class PersistentLogBuffer(LogBuffer):
    def __init__(self, store):
        self.store, self.key = store, None

    def bind(self, obj):
        self.key = str(obj.objectIdentifier)

    def __len__(self):
        return self.store.db.execute("SELECT count(*) FROM trend_records WHERE object_id=?",(self.key,)).fetchone()[0]

    def __getitem__(self, index):
        records = [SQLiteLogBuffer.decode_record(row[0]) for row in self.store.db.execute(
            "SELECT record FROM trend_records WHERE object_id=? ORDER BY seq",(self.key,)).fetchall()]
        return records[index]

    def append(self, record):
        self.store.db.execute("INSERT INTO trend_records(object_id,record) VALUES(?,?)",
                              (self.key, SQLiteLogBuffer.encode_record(record)))

    def drop_oldest(self, count=1):
        self.store.db.execute("DELETE FROM trend_records WHERE seq IN (SELECT seq FROM trend_records WHERE object_id=? ORDER BY seq LIMIT ?)",
                              (self.key,max(0,count)))

    def clear(self):
        self.store.db.execute("DELETE FROM trend_records WHERE object_id=?",(self.key,))

    def load_state(self):
        row = self.store.db.execute("SELECT state FROM trend_state WHERE object_id=?",(self.key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_state(self, **state):
        # Match the upstream LogBuffer contract: absent optional counters are not
        # integers and must not be emitted as invalid snapshot state.
        state={key:int(value) for key,value in state.items()
               if key in {"totalRecordCount","lastNotifyRecord"} and value is not None}
        self.store.db.execute("INSERT INTO trend_state VALUES(?,?) ON CONFLICT(object_id) DO UPDATE SET state=excluded.state",
                              (self.key,json.dumps(state)))

    def close(self):
        # The application Store owns the connection, including backup transactions.
        pass


class PersistentFile(FileObject):
    _vendor_id = None

    def __init__(self, spec, store):
        self._limit, self._store = spec.max_bytes, store
        self._key = f"file,{spec.instance}"
        row=store.db.execute("SELECT data FROM file_data WHERE object_id=?",(self._key,)).fetchone()
        data=bytes(row[0]) if row else spec.initial_text.encode()
        if len(data)>self._limit:
            raise ValueError("Stored file exceeds configured capacity")
        super().__init__(data=data,objectIdentifier=("file",spec.instance),objectName=spec.name,
                         readOnly=spec.read_only,fileType="application/octet-stream")
        self.add_data_monitor(self._persist)
        self._persist(b"", data)

    def _persist(self, old, new):
        self._store.db.execute("INSERT INTO file_data VALUES(?,?) ON CONFLICT(object_id) DO UPDATE SET data=excluded.data",
                                (self._key,bytes(new)))

    def set_data(self, data):
        if len(data)>self._limit:
            raise ExecutionError("resources","noSpaceToWriteProperty")
        super().set_data(data)

    async def write_stream(self, position, data):
        start=len(self.data) if position == -1 else position
        if start<0 or start+len(data)>self._limit:
            raise ExecutionError("resources","noSpaceToWriteProperty")
        return await super().write_stream(position, data)

    async def write_property(self, attr, value, index=None, priority=None):
        if str(attr) in {"file-size","fileSize"} and int(value)>self._limit:
            raise ExecutionError("resources","noSpaceToWriteProperty")
        return await super().write_property(attr,value,index,priority)


class ManagedSchedule(ScheduleObject):
    _vendor_id = None

    def _pre_delete(self):
        # Application.close() closes transports, not object timers.
        handle = getattr(self, "_interpret_schedule_handle", None)
        if handle is not None:
            handle.cancel()
            self._interpret_schedule_handle = None
        super()._pre_delete()


class ManagedAlarm(AnalogValueObjectIR):
    _vendor_id = None

    async def _post_init(self):
        # Evaluate the configured initial value only after Notification Class
        # references are bound. Use the upstream algorithm, including Time_Delay,
        # rather than manufacturing an event or waiting for the first write.
        if self._app is None:
            return
        await super()._post_init()
        self._event_algorithm._execute()

    def _pre_delete(self):
        algorithm = self._event_algorithm
        algorithm._execute_enabled = False
        for name in ("_execute_handle", "_transition_timeout_handle"):
            handle = getattr(algorithm, name, None)
            if handle is not None:
                handle.cancel()
                setattr(algorithm, name, None)
        algorithm.unbind()
        super()._pre_delete()


class CalendarObject(LocalObject, StandardCalendar):
    _vendor_id = None

    @property
    def presentValue(self):
        return Boolean(any(date_in_calendar_entry(Date.now(),entry) for entry in (self.dateList or [])))

    @presentValue.setter
    def presentValue(self, value):
        pass


def calendar_entries(spec: CalendarSpec):
    return [CalendarEntry(date=Date(d.isoformat())) for d in spec.dates]+[
        CalendarEntry(dateRange=DateRange(startDate=Date(a.isoformat()),endDate=Date(b.isoformat())))
        for a,b in spec.ranges]


def schedule_parts(spec: ScheduleSpec):
    datatype={"real":Real,"unsigned":Unsigned,"boolean":Boolean,"binary":BinaryPV}[spec.datatype]
    def cast(value):
        return Null(()) if value is None else datatype(value)
    def times(entries):
        return [TimeValue(time=Time(t.time),value=cast(t.value)) for t in entries]
    weekly=[DailySchedule(daySchedule=times(day)) for day in spec.weekly]
    exceptions=[SpecialEvent(
        period=SpecialEventPeriod(calendarEntry=CalendarEntry(date=Date(e.date.isoformat()))),
        listOfTimeValues=times(e.transitions),eventPriority=e.priority) for e in spec.exceptions]
    return cast(spec.default),weekly,exceptions


def build_managed(profile, store):
    prepare_storage(store)
    objects=[]
    for spec in profile.calendars:
        objects.append(CalendarObject(objectIdentifier=("calendar",spec.instance),objectName=spec.name,
                                      dateList=calendar_entries(spec)))
    for spec in profile.schedules:
        default,weekly,exceptions=schedule_parts(spec)
        targets=[DeviceObjectPropertyReference(objectIdentifier=ObjectIdentifier(oid),propertyIdentifier="present-value")
                 for oid in spec.targets]
        objects.append(ManagedSchedule(objectIdentifier=("schedule",spec.instance),objectName=spec.name,
            presentValue=default,scheduleDefault=default,weeklySchedule=weekly,exceptionSchedule=exceptions,
            effectivePeriod=DateRange(startDate=Date(spec.start.isoformat()),endDate=Date(spec.end.isoformat())),
            listOfObjectPropertyReferences=targets,priorityForWriting=spec.priority,outOfService=False))
    for spec in profile.files:
        objects.append(PersistentFile(spec,store))
    for spec in profile.trends:
        objects.append(TrendLogObject(log_buffer=PersistentLogBuffer(store),
            objectIdentifier=("trend-log",spec.instance),objectName=spec.name,
            enable=spec.enabled,stopWhenFull=spec.stop_when_full,bufferSize=spec.buffer_size,
            loggingType=spec.mode,logInterval=spec.interval_centiseconds,
            logDeviceObjectProperty=DeviceObjectPropertyReference(
                objectIdentifier=ObjectIdentifier(spec.source_object),propertyIdentifier=spec.source_property)))
    notification_classes={}
    for spec in profile.alarms:
        if spec.notification_class in notification_classes and notification_classes[spec.notification_class]!=spec.ack_required:
            raise ValueError("Alarm objects sharing a Notification Class must agree on ack_required")
        notification_classes[spec.notification_class]=spec.ack_required
    for number,ack in notification_classes.items():
        objects.append(NotificationClassObject(objectIdentifier=("notification-class",number),
            objectName=f"NotificationClass-{number}",notificationClass=number,priority=[100,100,100],
            ackRequired=[ack,ack,ack],recipientList=[]))
    for spec in profile.alarms:
        objects.append(ManagedAlarm(objectIdentifier=("analog-value",spec.instance),objectName=spec.name,
            presentValue=spec.initial_value,relinquishDefault=spec.initial_value,units=spec.units,covIncrement=0.1,
            timeDelay=spec.time_delay,timeDelayNormal=spec.time_delay,notificationClass=spec.notification_class,
            highLimit=spec.high_limit,lowLimit=spec.low_limit,deadband=spec.deadband,
            limitEnable=[1,1],eventEnable=[1,1,1],ackedTransitions=[1,1,1],notifyType="alarm",
            eventTimeStamps=[TimeStamp(sequenceNumber=0) for _ in range(3)],eventDetectionEnable=True,
            eventState="normal",outOfService=False))
    return objects
