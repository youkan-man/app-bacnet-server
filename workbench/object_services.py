"""Bounded BACnet object/list lifecycle services; no host filesystem or code execution."""
from bacpypes3.apdu import CreateObjectACK, CreateObjectError, SimpleAckPDU
from bacpypes3.basetypes import ErrorType
from bacpypes3.constructeddata import List as BACnetList
from bacpypes3.errors import ExecutionError
from bacpypes3.primitivedata import ObjectIdentifier,ObjectType,PropertyIdentifier
from .encoding import json_value
from .extensions import build_point,point_class
from .models import Point

SUPPORTED_CREATE={ObjectType.analogValue,ObjectType.binaryValue,ObjectType.multiStateValue}


class ObjectServices:
    async def do_CreateObjectRequest(self,request):
        profile=self.workbench_profile
        spec=request.objectSpecifier
        if spec.objectIdentifier is not None:
            identifier=spec.objectIdentifier;kind=identifier[0]
        else:
            kind=spec.objectType
            available=next((n for n in range(1000) if ObjectIdentifier((kind,n)) not in self.objectIdentifier),None)
            if available is None:
                raise ExecutionError("resources","noSpaceForObject")
            identifier=ObjectIdentifier((kind,available))
        if kind not in SUPPORTED_CREATE:
            raise ExecutionError("object","unsupportedObjectType")
        if len(self.objectIdentifier)>=1000:
            raise ExecutionError("resources","noSpaceForObject")
        if identifier in self.objectIdentifier:
            raise ExecutionError("object","objectIdentifierAlreadyExists")
        defaults={"present-value":0.0,"relinquish-default":0.0,"units":"no-units","cov-increment":0.1}
        if kind==ObjectType.binaryValue:
            defaults={"present-value":"inactive","relinquish-default":"inactive"}
        elif kind==ObjectType.multiStateValue:
            defaults={"present-value":1,"relinquish-default":1,"number-of-states":2}
        point=Point(identifier=str(identifier),name="Created-"+str(identifier),commandable=True,properties=defaults)
        cls=point_class(profile,point)
        seen=set()
        for index,initial in enumerate(request.listOfInitialValues or [],1):
            prop=initial.propertyIdentifier
            if prop in seen or initial.propertyArrayIndex is not None or initial.priority is not None:
                await self.response(CreateObjectError(errorType=ErrorType(errorClass="property",errorCode="invalidArrayIndex"),firstFailedElementNumber=index,context=request));return
            seen.add(prop)
            datatype=cls.get_property_type(prop)
            try:
                if datatype is None or str(prop) in {"object-identifier","object-type","priority-array"}:
                    raise ValueError("Property cannot be initialized")
                value=json_value(initial.propertyValue.cast_out(datatype))
                if str(prop)=="object-name":point.name=value
                else:point.properties[str(prop)]=value
            except Exception:
                await self.response(CreateObjectError(errorType=ErrorType(errorClass="property",errorCode="invalidDataType"),firstFailedElementNumber=index,context=request));return
        if point.name in self.objectName:
            raise ExecutionError("object","duplicateName")
        try:
            obj=build_point(profile,Point.model_validate(point.model_dump()))
        except (ValueError,TypeError):
            raise ExecutionError("property","valueOutOfRange")
        self.add_object(obj)
        self._created_objects.add(obj.objectIdentifier)
        self.device_object.databaseRevision=(int(self.device_object.databaseRevision)+1)%4294967296
        if self.event_sink:self.event_sink("object.created",{"object_id":str(obj.objectIdentifier),"persistence":"runtime_only"})
        await self.response(CreateObjectACK(objectIdentifier=obj.objectIdentifier,context=request))

    async def do_DeleteObjectRequest(self,request):
        obj=self.get_object_id(request.objectIdentifier)
        if not obj:raise ExecutionError("object","unknownObject")
        if obj.objectIdentifier not in self._created_objects:
            raise ExecutionError("object","objectDeletionNotPermitted")
        self.delete_object(obj);self._created_objects.remove(request.objectIdentifier)
        self.device_object.databaseRevision=(int(self.device_object.databaseRevision)+1)%4294967296
        if self.event_sink:self.event_sink("object.deleted",{"object_id":str(request.objectIdentifier)})
        await self.response(SimpleAckPDU(context=request))

    async def _list_change(self,request,remove=False):
        obj=self.get_object_id(request.objectIdentifier)
        if obj is None:raise ExecutionError("object","unknownObject")
        datatype=obj.get_property_type(request.propertyIdentifier)
        if datatype is None:raise ExecutionError("property","unknownProperty")
        if request.propertyArrayIndex is not None or not issubclass(datatype,BACnetList):
            raise ExecutionError("property","propertyIsNotAList")
        current=await obj.read_property(request.propertyIdentifier)
        additions=request.listOfElements.cast_out(datatype)
        if len(additions)>1024 or len(current)+len(additions)>4096:
            raise ExecutionError("resources","noSpaceToAddListElement")
        values=list(current)
        for value in additions:
            if remove:
                match=next((i for i,v in enumerate(values) if json_value(v)==json_value(value)),None)
                if match is None:raise ExecutionError("services","listElementNotFound")
                values.pop(match)
            else:values.append(value)
        await obj.write_property(request.propertyIdentifier,datatype(values))
        await self.response(SimpleAckPDU(context=request))

    async def do_AddListElementRequest(self,request):
        await self._list_change(request)

    async def do_RemoveListElementRequest(self,request):
        await self._list_change(request,True)
