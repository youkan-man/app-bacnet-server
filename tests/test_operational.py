"""Behavioral workflows exercised over actual BACnet UDP."""
import asyncio
from datetime import date
import socket
import pytest
from pydantic import ValidationError

from bacpypes3.primitivedata import Date,Time,Real,ObjectIdentifier
from workbench.models import Profile, default_profile, Read, Write, Discover
from workbench.operational_models import (
    ScheduleSpec, TrendRead,FileRead,FileWrite,AlarmRead,AlarmAck,CalendarSpec,FileSpec,
)
from workbench.operations import Operations
from workbench.protocol import Runtime
from workbench.store import Store
from workbench.errors import WorkbenchError


def free_port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


def profile():
    p=default_profile("server").model_dump()
    p["network"]["address"]=f"127.0.0.1:{free_port()}"
    p["device"]["accept_network_writes"]=True
    p.update(
        schedules=[{"instance":1,"name":"Weekly","default":18.0,
                    "weekly":[[{"time":"08:00","value":21.0},{"time":"18:00","value":None}]]+[[] for _ in range(6)],
                    "exceptions":[{"date":"2026-12-21","priority":1,"transitions":[{"time":"09:00","value":17.0}]}]}],
        calendars=[{"instance":1,"name":"Holidays","dates":[date.today().isoformat()]}],
        files=[{"instance":1,"name":"Document","initial_text":"hello BACnet","read_only":False,"max_bytes":64}],
        trends=[{"instance":1,"name":"Temperature history","source_object":"analog-input,1","mode":"triggered","buffer_size":16}],
        alarms=[{"instance":10,"name":"High temperature","initial_value":20.0}],
    )
    return Profile.model_validate(p)


@pytest.fixture
async def live(tmp_path):
    p=profile();cp=default_profile("client");cp.network.address=f"127.0.0.1:{free_port()}"
    ss,cs=Store(tmp_path/"state.db",p),Store(":memory:",cp)
    server,client=Runtime(ss,"server"),Runtime(cs,"client")
    try:
        await server.start();await client.start()
        await client.discover_devices(Discover(address=p.network.address,timeout=.5))
        await asyncio.sleep(.05)
        yield server,client,p.network.address,ss,cs
    finally:
        await client.stop();await server.stop();ss.close();cs.close()
        await asyncio.sleep(.05)


async def test_calendar_and_schedule_evaluation(live):
    server,client,address,*_=live
    assert await client.read(Read(address=address,object_id="calendar,1",property_id="present-value")) in [True,1]
    schedule=server.app.get_object_id(ObjectIdentifier("schedule,1"))
    assert float(schedule.eval(Date("2026-12-14"),Time("10:00"))[0]) == 21.0
    assert float(schedule.eval(Date("2026-12-14"),Time("19:00"))[0].get_value()) == 18.0
    assert float(schedule.eval(Date("2026-12-21"),Time("10:00"))[0]) == 17.0
    rows=await Operations(client).structured_read(__import__('workbench.operational_models',fromlist=['RemoteObject']).RemoteObject(
        address=address,object_id="schedule,1"),"schedule")
    assert len(rows)==7 and not any(row["error"] for row in rows)
    assert next(row["value"] for row in rows if row["property_id"]=="object-name")=="Weekly"


async def test_file_service_persistence_and_bounds(live):
    server,client,address,ss,_=live
    ops=Operations(client)
    first=await ops.file_read(FileRead(address=address,object_id="file,1",count=5))
    assert first["text"]=="hello" and first["next_position"]==5 and not first["eof"]
    client.arm()
    response=await ops.file_write(FileWrite(address=address,object_id="file,1",start=6,data_hex=b"WORLD!".hex(),confirm="WRITE"))
    assert response["acknowledged"]
    assert (await ops.file_read(FileRead(address=address,object_id="file,1")))["text"]=="hello WORLD!"
    with pytest.raises(WorkbenchError):
        await ops.file_write(FileWrite(address=address,object_id="file,1",start=64,data_hex="01",confirm="WRITE"))
    assert len(ss.db.execute("SELECT data FROM file_data").fetchone()[0])==12
    await server.stop();await server.start();await asyncio.sleep(.05)
    assert (await ops.file_read(FileRead(address=address,object_id="file,1")))["text"]=="hello WORLD!"


async def test_persistent_trend_read_range_and_restart(live):
    server,client,address,ss,_=live
    log=server.app.get_object_id(ObjectIdentifier("trend-log,1"))
    log.record(Real(21.5));log.record(Real(22.25));log.record(Real(23.0))
    before=int(log.totalRecordCount)
    ops=Operations(client)
    values=await ops.trend_read(TrendRead(address=address,object_id="trend-log,1",first=1,count=16))
    assert values["count"]>=3
    assert any(record["log-datum"].get("real-value")==22.25 for record in values["records"])
    assert len(values["result_flags"])==3
    await server.stop();await server.start();await asyncio.sleep(.05)
    log=server.app.get_object_id(ObjectIdentifier("trend-log,1"))
    assert int(log.totalRecordCount)>=before
    restored=await ops.trend_read(TrendRead(address=address,object_id="trend-log,1",first=1,count=16))
    assert any(record["log-datum"].get("real-value")==22.25 for record in restored["records"])
    sequence=await ops.trend_read(TrendRead(address=address,object_id="trend-log,1",mode="sequence",first=1,count=2))
    assert sequence["count"]==2 and sequence["first_sequence_number"] is not None


async def test_actual_alarm_transition_ack_and_stale_timestamp(live):
    server,client,address,*_=live
    client.arm();ops=Operations(client)
    await client.write(Write(address=address,object_id="analog-value,10",value=40.0,priority=8,confirm="WRITE"))
    for _ in range(50):
        result=await ops.alarm_read(AlarmRead(address=address))
        if result["items"]:break
        await asyncio.sleep(.02)
    assert result["items"], "No actual intrinsic event transition"
    alarm=result["items"][0]
    assert alarm["event-state"]=="high-limit"
    assert alarm["acknowledged-transitions"][0] == 0
    ack=AlarmAck(address=address,object_id="analog-value,10",state="high-limit",
                 timestamp=alarm["event-timestamps"][0],source="test-operator",confirm="ACKNOWLEDGE")
    assert (await ops.alarm_ack(ack))["acknowledged"]
    result=await ops.alarm_read(AlarmRead(address=address))
    assert result["items"][0]["acknowledged-transitions"][0] == 1
    bad=ack.model_copy(update={"timestamp":{"sequence-number":42}})
    with pytest.raises(WorkbenchError) as failure:
        await ops.alarm_ack(bad)
    assert failure.value.code=="bacnet_error"


@pytest.mark.parametrize("data",[
 {"weekly":[[]]},
 {"weekly":[[{"time":"18:00","value":1},{"time":"08:00","value":2}]]+[[]]*6},
 {"priority":6},{"datatype":"unsigned","default":-1},
 {"start":"2030-01-01","end":"2020-01-01"},
])
def test_schedule_invalid(data):
    with pytest.raises(ValidationError):ScheduleSpec(instance=1,name="invalid",**data)


def test_aggregate_limits_and_duplicates():
    p=default_profile("server").model_dump()
    p["alarms"]=[{"instance":1,"name":"Zone temperature"}]
    with pytest.raises(ValidationError):Profile.model_validate(p)
    p=default_profile("server").model_dump()
    p["trends"]=[{"instance":i,"name":f"Log{i}","source_object":"analog-input,1","buffer_size":10000} for i in range(3)]
    with pytest.raises(ValidationError):Profile.model_validate(p)


async def test_remote_schedule_calendar_write(live):
    from workbench.operational_models import ScheduleWrite,CalendarWrite,CalendarSpec,ScheduleSpec,RemoteObject
    from datetime import date
    server,client,address,*_=live
    client.arm();ops=Operations(client)
    schedule=ScheduleSpec(instance=1,name='Remote schedule',datatype='real',default=16.,
        weekly=[[{'time':'08:00','value':22.5},{'time':'18:00','value':None}]]+[[]]*6)
    result=await ops.structured_write(ScheduleWrite(address=address,object_id='schedule,1',definition=schedule,confirm='WRITE'),'schedule')
    assert result['acknowledged']
    result=await ops.structured_read(RemoteObject(address=address,object_id='schedule,1'),'schedule')
    assert any('22.5' in str(item['value']) for item in result)
    today=date.today()
    result=await ops.structured_write(CalendarWrite(address=address,object_id='calendar,1',
        definition=CalendarSpec(instance=1,name='Calendar',dates=[today]),confirm='WRITE'),'calendar')
    assert result['acknowledged']
    assert await client.read(Read(address=address,object_id='calendar,1',property_id='present-value'))


@pytest.mark.parametrize("delay", [0, 1])
async def test_initial_alarm_is_evaluated_without_a_write(tmp_path, delay):
    p = profile()
    p.alarms[0].initial_value = 35.0
    p.alarms[0].time_delay = delay
    store = Store(tmp_path / "initial-alarm.db", p)
    runtime = Runtime(store, "server")
    try:
        await runtime.start()
        alarm = runtime.app.get_object_id(ObjectIdentifier("analog-value,10"))
        if delay:
            assert str(alarm.eventState) == "normal"
            await asyncio.sleep(0.2)
            assert str(alarm.eventState) == "normal"
        for _ in range(150):
            if str(alarm.eventState) == "high-limit":
                break
            await asyncio.sleep(0.01)
        assert str(alarm.eventState) == "high-limit"
        assert not alarm.ackedTransitions[0]
        result = await Operations(runtime).alarm_read(AlarmRead(address=p.network.address))
        assert result["items"][0]["event-state"] == "high-limit"
        assert runtime.stats["requests"] == 1  # Only the event query; no seed write.
    finally:
        await runtime.stop()
        store.close()


async def test_stop_releases_trend_schedule_and_alarm_timers(tmp_path):
    p = profile()
    p.trends[0].mode = "polled"
    p.trends[0].interval_centiseconds = 10
    p.alarms[0].initial_value = 35.0
    p.alarms[0].time_delay = 1
    store = Store(tmp_path / "lifecycle.db", p)
    runtime = Runtime(store, "server")
    try:
        await runtime.start()
        await asyncio.sleep(0.15)
        trend = runtime.app.get_object_id(ObjectIdentifier("trend-log,1"))
        schedule = runtime.app.get_object_id(ObjectIdentifier("schedule,1"))
        alarm = runtime.app.get_object_id(ObjectIdentifier("analog-value,10"))
        await runtime.stop()
        before = store.db.execute("SELECT count(*) FROM trend_records").fetchone()[0]
        assert not trend._started
        assert schedule._interpret_schedule_handle is None
        assert alarm._event_algorithm._transition_timeout_handle is None
        await asyncio.sleep(1.1)
        assert store.db.execute("SELECT count(*) FROM trend_records").fetchone()[0] == before
        assert str(alarm.eventState) == "normal"
    finally:
        await runtime.stop()
        store.close()


async def test_structured_read_keeps_names_and_partial_errors(live):
    from workbench.operational_models import RemoteObject
    server,client,address,*_=live
    ops=Operations(client)
    rows=await ops.structured_read(RemoteObject(address=address,object_id="calendar,1"),"calendar")
    name=next(row for row in rows if row["property_id"]=="object-name")
    assert name["error"] is False
    assert name["value"]=="Holidays"
    partial=await ops.structured_read(RemoteObject(address=address,object_id="analog-input,1"),"calendar")
    failure=next(row for row in partial if row["property_id"]=="date-list")
    assert failure["error"] is True and failure["value"] != []
    with pytest.raises(WorkbenchError,match="unknown-object"):
        await ops.structured_read(RemoteObject(address=address,object_id="calendar,999"),"calendar")
