"""Typed client workflows. The selected remote device owns every result."""
from bacpypes3.apdu import (
    GetEventInformationRequest, GetEventInformationACK, AcknowledgeAlarmRequest,
    ReadRangeRequest, ReadRangeACK, SimpleAckPDU,
)
from bacpypes3.basetypes import Range, RangeByPosition, RangeBySequenceNumber, RangeByTime, DateTime, TimeStamp, PropertyIdentifier
from bacpypes3.constructeddata import ListOf
from bacpypes3.json import json_to_sequence
from bacpypes3.primitivedata import ObjectIdentifier, Date, Time
from bacpypes3.vendor import get_vendor_info

from .encoding import json_value
from .errors import WorkbenchError
from .operational_models import TrendRead, FileRead, FileWrite, AlarmRead, AlarmAck, RemoteObject


class Operations:
    def __init__(self, runtime):
        self.runtime=runtime

    async def trend_read(self, request: TrendRead):
        runtime=self.runtime;app=runtime._live();target=await runtime.resolve_target(request.address)
        async def perform():
            objid=await app.parse_object_identifier(request.object_id,device_address=target,vendor_identifier=None)
            prop=PropertyIdentifier("log-buffer")
            if request.mode=="position":
                selected=Range(byPosition=RangeByPosition(referenceIndex=request.first,count=request.count))
            elif request.mode=="sequence":
                selected=Range(bySequenceNumber=RangeBySequenceNumber(referenceSequenceNumber=request.first,count=request.count))
            else:
                selected=Range(byTime=RangeByTime(referenceTime=DateTime(date=Date(request.date),time=Time(request.time)),count=request.count))
            response=await app.request(ReadRangeRequest(objectIdentifier=objid,propertyIdentifier=prop,range=selected,destination=target))
            if not isinstance(response,ReadRangeACK):
                return response
            info=await app.get_vendor_info(device_address=target)
            cls=info.get_object_class(objid[0])
            datatype=cls.get_property_type(prop) if cls else None
            if datatype is None:
                raise ValueError("No log-buffer datatype for selected object")
            records=response.itemData.cast_out(datatype)
            return {"records":json_value(records),"count":int(response.itemCount),
                    "result_flags":list(response.resultFlags),
                    "first_sequence_number":int(response.firstSequenceNumber) if response.firstSequenceNumber is not None else None,
                    "more_items":bool(response.resultFlags[2])}
        return await runtime._execute("trend.read_range",request.model_dump(),perform)

    async def file_read(self, request: FileRead):
        runtime=self.runtime;app=runtime._live();target=await runtime.resolve_target(request.address)
        async def perform():
            if request.mode=="record":
                eof,start,count,records=await app.read_record(target,request.object_id,request.start,min(request.count,64))
                return {"eof":bool(eof),"start":int(start),"count":int(count),
                        "records_hex":[bytes(r).hex() for r in records]}
            eof,start,data=await app.read_stream(target,request.object_id,request.start,request.count)
            raw=bytes(data)
            return {"eof":bool(eof),"start":int(start),"count":len(raw),"next_position":int(start)+len(raw),
                    "data_hex":raw.hex(),"text":raw.decode("utf-8",errors="replace")}
        return await runtime._execute("file.read",request.model_dump(),perform)

    async def file_write(self, request: FileWrite):
        runtime=self.runtime;app=runtime._live();target=await runtime.resolve_target(request.address)
        async def perform():
            start=await app.write_stream(target,request.object_id,request.start,bytes.fromhex(request.data_hex))
            return {"acknowledged":True,"position":int(start),"count":len(request.data_hex)//2}
        return await runtime._execute("file.write",request.model_dump(exclude={"confirm","data_hex"}),perform,mutation=True)

    async def alarm_read(self, request: AlarmRead):
        runtime=self.runtime;app=runtime._live();target=await runtime.resolve_target(request.address)
        async def perform():
            apdu=GetEventInformationRequest(destination=target)
            if request.after:
                apdu.lastReceivedObjectIdentifier=ObjectIdentifier(request.after)
            response=await app.request(apdu)
            if not isinstance(response,GetEventInformationACK):
                return response
            items=[]
            for summary in response.listOfEventSummaries:
                row=json_value(summary)
                row["acknowledged-transitions"]=[bool(v) for v in summary.acknowledgedTransitions]
                row["event-enable"]=[bool(v) for v in summary.eventEnable]
                items.append(row)
            return {"items":items,"more_events":bool(response.moreEvents),
                    "cursor":str(response.listOfEventSummaries[-1].objectIdentifier) if response.listOfEventSummaries else None}
        return await runtime._execute("alarm.read",request.model_dump(),perform)

    async def alarm_ack(self, request: AlarmAck):
        runtime=self.runtime;app=runtime._live();target=await runtime.resolve_target(request.address)
        async def perform():
            raw=dict(request.timestamp)
            timestamp=json_to_sequence(raw,TimeStamp)
            if raw:
                raise ValueError("Unknown event timestamp fields")
            response=await app.request(AcknowledgeAlarmRequest(
                acknowledgingProcessIdentifier=request.process_id,eventObjectIdentifier=ObjectIdentifier(request.object_id),
                eventStateAcknowledged=request.state,timestamp=timestamp,acknowledgmentSource=request.source,
                timeOfAcknowledgment=TimeStamp.as_datetime(),destination=target))
            if not isinstance(response,SimpleAckPDU):
                return response
            return {"acknowledged":True}
        return await runtime._execute("alarm.ack",request.model_dump(mode="json",exclude={"confirm"}),perform,mutation=True)

    async def structured_read(self, request: RemoteObject, kind: str):
        props={"schedule":["object-name","weekly-schedule","exception-schedule","schedule-default","effective-period","priority-for-writing","list-of-object-property-references"],
               "calendar":["object-name","date-list","present-value"]}[kind]
        return await self.runtime.read_multiple(request.address,[{"object_id":request.object_id,"properties":props}])

    async def structured_write(self,request,kind):
        from bacpypes3.apdu import WritePropertyMultipleRequest
        from bacpypes3.basetypes import DateRange,DeviceObjectPropertyReference,PropertyValue,WriteAccessSpecification
        from bacpypes3.constructeddata import AnyAtomic
        from .managed_objects import schedule_parts,calendar_entries
        runtime=self.runtime;app=runtime._live();target=await runtime.resolve_target(request.address)
        async def perform():
            objid=ObjectIdentifier(request.object_id)
            if str(objid[0])!=kind:
                raise ValueError("Selected object type does not match the editor")
            cls=get_vendor_info(0).get_object_class(objid[0])
            spec=request.definition
            if kind=="calendar":
                values={"date-list":calendar_entries(spec)}
            else:
                default,weekly,exceptions=schedule_parts(spec)
                values={"schedule-default":default,"weekly-schedule":weekly,"exception-schedule":exceptions,
                    "effective-period":DateRange(startDate=Date(spec.start.isoformat()),endDate=Date(spec.end.isoformat())),
                    "priority-for-writing":spec.priority,
                    "list-of-object-property-references":[DeviceObjectPropertyReference(
                        objectIdentifier=ObjectIdentifier(o),propertyIdentifier="present-value") for o in spec.targets]}
            properties=[]
            for name,value in values.items():
                prop=PropertyIdentifier(name);datatype=cls.get_property_type(prop)
                typed=value if isinstance(value,datatype) or issubclass(datatype,AnyAtomic) else datatype(value)
                properties.append(PropertyValue(propertyIdentifier=prop,propertyValue=typed))
            response=await app.request(WritePropertyMultipleRequest(
                listOfWriteAccessSpecifications=[WriteAccessSpecification(objectIdentifier=objid,listOfProperties=properties)],destination=target))
            if not isinstance(response,SimpleAckPDU):
                return response
            return {"acknowledged":True,"properties":list(values),"persistence":"owned_by_remote_device"}
        return await runtime._execute(kind+".write",request.model_dump(mode="json",exclude={"confirm"}),perform,mutation=True)
