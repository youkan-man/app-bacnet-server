"""Alarm/event services bound to the stack's real object event state."""
from bacpypes3.apdu import (
    GetEventInformationACK, GetAlarmSummaryACK, SimpleAckPDU,
)
from bacpypes3.basetypes import (
    GetEventInformationEventSummary, GetAlarmSummaryAlarmSummary, EventTransitionBits,
    EventState, NotifyType, TimeStamp,
)
from bacpypes3.errors import ExecutionError
from .encoding import json_value


def transition_index(state):
    return 2 if state == EventState.normal else 1 if state == EventState.fault else 0


def stamp_bytes(stamp):
    return json_value(stamp)


class EventServices:
    def _event_objects(self):
        result=[]
        for obj in self.objectIdentifier.values():
            if getattr(obj,"eventTimeStamps",None) is None or getattr(obj,"ackedTransitions",None) is None:
                continue
            if obj.eventState != EventState.normal or not all(obj.ackedTransitions):
                result.append(obj)
        return sorted(result,key=lambda obj:(int(obj.objectIdentifier[0]),int(obj.objectIdentifier[1])))

    async def do_GetEventInformationRequest(self, apdu):
        objects=self._event_objects()
        if apdu.lastReceivedObjectIdentifier is not None:
            after=tuple(map(int,apdu.lastReceivedObjectIdentifier))
            objects=[o for o in objects if tuple(map(int,o.objectIdentifier))>after]
        selected=objects[:16]
        summaries=[]
        for obj in selected:
            nc=getattr(obj,"_notification_class_object",None)
            priorities=nc.priority if nc else [255,255,255]
            summaries.append(GetEventInformationEventSummary(
                objectIdentifier=obj.objectIdentifier,eventState=obj.eventState,
                acknowledgedTransitions=obj.ackedTransitions,eventTimestamps=list(obj.eventTimeStamps),
                notifyType=obj.notifyType,eventEnable=obj.eventEnable,eventPriorities=list(priorities)))
        await self.response(GetEventInformationACK(listOfEventSummaries=summaries,
                                                  moreEvents=len(objects)>len(selected),context=apdu))

    async def do_GetAlarmSummaryRequest(self, apdu):
        objects=[obj for obj in self._event_objects() if obj.eventState != EventState.normal and obj.notifyType==NotifyType.alarm]
        await self.response(GetAlarmSummaryACK(listOfAlarmSummaries=[GetAlarmSummaryAlarmSummary(
            objectIdentifier=obj.objectIdentifier,alarmState=obj.eventState,
            acknowledgedTransitions=obj.ackedTransitions) for obj in objects],context=apdu))

    async def do_AcknowledgeAlarmRequest(self, apdu):
        obj=self.get_object_id(apdu.eventObjectIdentifier)
        if obj is None:
            raise ExecutionError("object","unknownObject")
        stamps=getattr(obj,"eventTimeStamps",None)
        bits=getattr(obj,"ackedTransitions",None)
        if stamps is None or bits is None:
            raise ExecutionError("services","noAlarmConfigured")
        index=transition_index(apdu.eventStateAcknowledged)
        if stamp_bytes(stamps[index]) != stamp_bytes(apdu.timestamp):
            raise ExecutionError("services","invalidTimestamp")
        if bits[index]:
            # A duplicate acknowledgment with the exact event timestamp is idempotent.
            await self.response(SimpleAckPDU(context=apdu))
            return
        values=list(bits)
        values[index]=1
        obj.ackedTransitions=EventTransitionBits(values)
        if self.event_sink:
            self.event_sink("alarm.acknowledged",{
                "object_id":str(obj.objectIdentifier),"state":str(apdu.eventStateAcknowledged),
                "source":str(apdu.acknowledgmentSource),"timestamp":json_value(apdu.timestamp),
                "peer":str(apdu.pduSource)})
        algorithm=getattr(obj,"_event_algorithm",None)
        nc=getattr(obj,"_notification_class_object",None)
        if algorithm and nc and nc.recipientList:
            # Notify the configured recipients that this exact transition was acknowledged.
            await algorithm.send_notifications({
                "initiatingDeviceIdentifier":self.device_object.objectIdentifier,
                "eventObjectIdentifier":obj.objectIdentifier,"timestamp":apdu.timeOfAcknowledgment,
                "notificationClass":obj.notificationClass,"priority":nc.priority[index],
                "messageText":str(apdu.acknowledgmentSource),"notifyType":NotifyType.ackNotification,
                "toState":apdu.eventStateAcknowledged,"eventType":algorithm.event_type,
            })
        await self.response(SimpleAckPDU(context=apdu))

    async def do_ConfirmedEventNotificationRequest(self, apdu):
        if self.event_sink:
            self.event_sink("alarm.notification",{"peer":str(apdu.pduSource),"event":json_value(apdu)})
        await self.response(SimpleAckPDU(context=apdu))

    async def do_UnconfirmedEventNotificationRequest(self, apdu):
        if self.event_sink:
            self.event_sink("alarm.notification",{"peer":str(apdu.pduSource),"event":json_value(apdu)})
