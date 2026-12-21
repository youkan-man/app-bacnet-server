import asyncio
import pytest
from bacpypes3.apdu import CreateObjectRequest,CreateObjectACK,DeleteObjectRequest,AddListElementRequest,RemoveListElementRequest,SimpleAckPDU,ErrorRejectAbortNack
from bacpypes3.basetypes import CreateObjectRequestObjectSpecifier,PropertyValue,CalendarEntry
from bacpypes3.primitivedata import CharacterString,Real,Date
from bacpypes3.constructeddata import ListOf
from test_operational import live
from workbench.models import Read


async def test_actual_create_delete_and_configured_object_protection(live):
    server,client,address,*_=live
    target=client.target(address)
    request=CreateObjectRequest(objectSpecifier=CreateObjectRequestObjectSpecifier(objectIdentifier='analog-value,55'),listOfInitialValues=[
        PropertyValue(propertyIdentifier='object-name',propertyValue=CharacterString('Created over BACnet')),
        PropertyValue(propertyIdentifier='present-value',propertyValue=Real(12.5)),
        PropertyValue(propertyIdentifier='relinquish-default',propertyValue=Real(12.5)),
    ],destination=target)
    result=await client.app.request(request)
    assert isinstance(result,CreateObjectACK)
    assert await client.read(Read(address=address,object_id='analog-value,55'))==12.5
    result=await client.app.request(DeleteObjectRequest(objectIdentifier='analog-value,55',destination=target))
    assert isinstance(result,SimpleAckPDU)
    assert all(str(identifier)!='analog-value,55' for identifier in server.app.objectIdentifier)
    with pytest.raises(ErrorRejectAbortNack):
        await client.app.request(DeleteObjectRequest(objectIdentifier='device,100001',destination=target))


async def test_list_add_remove_is_atomic(live):
    server,client,address,*_=live
    target=client.target(address)
    value=ListOf(CalendarEntry)([CalendarEntry(date=Date('2030-01-01'))])
    for cls in [AddListElementRequest,RemoveListElementRequest]:
        response=await client.app.request(cls(objectIdentifier='calendar,1',propertyIdentifier='date-list',listOfElements=value,destination=target))
        assert isinstance(response,SimpleAckPDU)
    result=await client.read(Read(address=address,object_id='calendar,1',property_id='date-list'))
    assert all('2030-01-01' not in str(item) for item in result)
