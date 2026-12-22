"""Real TLS 1.3/WebSocket/BACnet-SC tests with ephemeral test-only PKI."""
import asyncio
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import socket
import ssl
import uuid

import pytest
from pydantic import ValidationError
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from bacpypes3.sc.hub import SCHubFunction
from bacpypes3.pdu import SecureConnectAddress

from workbench.models import Profile,default_profile,Discover,Read,Write
from workbench.protocol import Runtime
from workbench.store import Store
from workbench.secure_connect import Credentials,SecureConnectConfig,CertificateInstall
from workbench.errors import WorkbenchError


def free_tcp():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));return sock.getsockname()[1]


def ca(name="Test-only CA"):
    key=ec.generate_private_key(ec.SECP256R1());now=datetime.now(timezone.utc)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=3))
          .add_extension(x509.BasicConstraints(ca=True,path_length=1),critical=True)
          .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,None,None),critical=True)
          .sign(key,hashes.SHA256()))
    return key,cert


def leaf(key,issuer,name="Test-only node",expired=False):
    cakey,cacert=issuer;now=datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)]))
        .issuer_name(cacert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(days=2)).not_valid_after(now+timedelta(days=-1 if expired else 1))
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH,ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
        .sign(cakey,hashes.SHA256()))


def bundle(path,issuer,expired=False):
    path.mkdir(parents=True)
    key=ec.generate_private_key(ec.SECP256R1());cert=leaf(key,issuer,expired=expired)
    (path/"key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (path/"cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (path/"issuers.pem").write_bytes(issuer[1].public_bytes(serialization.Encoding.PEM))
    return Credentials(path)


def sc_profile(role,hub,vmac,failover=None):
    doc=default_profile(role).model_dump()
    doc["device"]["accept_network_writes"]=True
    doc["network"].update(transport="sc",address=vmac,allow_broadcast=True,
        timeout_seconds=5,secure_connect={"device_uuid":str(uuid.uuid4()),"primary_hub":hub,
        "failover_hub":failover,"minimum_reconnect":1,"maximum_reconnect":2,"connect_timeout":1,"heartbeat_timeout":2})
    return Profile.model_validate(doc)


@pytest.fixture(autouse=True)
def direct_connections(monkeypatch):
    for key in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy"):
        monkeypatch.delenv(key,raising=False)


async def test_sc_mutual_tls_read_write_and_failover(tmp_path):
    issuer=ca();hubcredentials=bundle(tmp_path/"hub",issuer)
    first,second=free_tcp(),free_tcp()
    hubs=[SCHubFunction(hubcredentials.context(True),f"127.0.0.1:{port}",uuid.uuid4(),
         lambda:SecureConnectAddress("0x02000000a001")) for port in (first,second)]
    for hub in hubs:await hub.start(retry_count=1)
    sp=sc_profile("server",f"wss://127.0.0.1:{first}","0x020000000001",f"wss://127.0.0.1:{second}")
    cp=sc_profile("client",f"wss://127.0.0.1:{first}","0x020000000002",f"wss://127.0.0.1:{second}")
    servercred=bundle(tmp_path/"server",issuer);clientcred=bundle(tmp_path/"client",issuer)
    ss,cs=Store(":memory:",sp),Store(":memory:",cp)
    server,client=Runtime(ss,"server",servercred.root),Runtime(cs,"client",clientcred.root)
    try:
        await server.start();await client.start()
        assert server.status()["transport_ready"]
        assert server.status()["wire_mode"]=="BACnet/SC"
        found=await client.discover_devices(Discover(address=sp.network.address,timeout=.5))
        assert any(d["instance"]==100001 for d in found)
        assert await client.read(Read(address=sp.network.address,object_id="analog-output,1"))==21.0
        client.arm()
        await client.write(Write(address=sp.network.address,object_id="analog-output,1",priority=8,value=25.0,confirm="WRITE"))
        assert await client.read(Read(address=sp.network.address,object_id="analog-output,1"))==25.0
        await hubs[0].close()
        for _ in range(100):
            await asyncio.sleep(.1)
            states=[r.status()["secure_connect"]["hub_state"] for r in (server,client)]
            if all("failover" in s for s in states):break
        else:pytest.fail(f"No failover: {states}")
        assert await client.read(Read(address=sp.network.address,object_id="analog-output,1"))==25.0
    finally:
        await client.stop();await server.stop()
        for hub in hubs:await hub.close()
        await asyncio.sleep(.1)
        ss.close();cs.close()


async def test_sc_rejects_untrusted_peer(tmp_path):
    trusted,untrusted=ca("Trusted"),ca("Untrusted")
    hubcred=bundle(tmp_path/"hub",trusted);port=free_tcp()
    hub=SCHubFunction(hubcred.context(True),f"127.0.0.1:{port}",uuid.uuid4(),lambda:SecureConnectAddress("0x02000000a001"))
    await hub.start(retry_count=1)
    bad=bundle(tmp_path/"bad",untrusted)
    # Own certificate is internally consistent but peer is not in the trust set.
    p=sc_profile("client",f"wss://127.0.0.1:{port}","0x020000000009")
    p.network.timeout_seconds=.5
    store=Store(":memory:",p);runtime=Runtime(store,"client",bad.root)
    try:
        with pytest.raises(WorkbenchError):await runtime.start()
        assert runtime.status()["phase"]=="error" and not runtime.status()["transport_ready"]
    finally:
        await runtime.stop();await hub.close();await asyncio.sleep(.1);store.close()


def test_expired_certificate_fails_before_connect(tmp_path):
    credentials=bundle(tmp_path/"expired",ca(),expired=True)
    with pytest.raises(ValueError,match="currently valid"):credentials.context()


@pytest.mark.parametrize("uri",["ws://127.0.0.1:443","https://127.0.0.1", "wss://user:secret@127.0.0.1", "wss://example.org", "wss://127.0.0.1?q=token", "wss://0.0.0.0"])
def test_invalid_hub_uris(uri):
    with pytest.raises(ValidationError):SecureConnectConfig(device_uuid=uuid.uuid4(),primary_hub=uri)


def test_csr_activation_matches_key_and_preserves_previous(tmp_path):
    credentials=Credentials(tmp_path/"credentials")
    csr=credentials.csr("Test-only Workbench",uuid.uuid4())
    assert "PRIVATE KEY" not in json.dumps(csr)
    parsed=x509.load_pem_x509_csr(csr["csr_pem"].encode())
    assert parsed.is_signature_valid
    with pytest.raises(WorkbenchError,match="pending"):credentials.csr("duplicate",uuid.uuid4())
    issuer=ca();otherkey=ec.generate_private_key(ec.SECP256R1())
    bad=CertificateInstall(certificate_pem=leaf(otherkey,issuer).public_bytes(serialization.Encoding.PEM).decode(),
        issuers_pem=issuer[1].public_bytes(serialization.Encoding.PEM).decode(),confirm="ACTIVATE")
    with pytest.raises(WorkbenchError,match="does not match"):credentials.activate(bad)
    key=serialization.load_pem_private_key((credentials.root/"pending-key.pem").read_bytes(),password=None)
    good=bad.model_copy(update={"certificate_pem":leaf(key,issuer).public_bytes(serialization.Encoding.PEM).decode()})
    metadata=credentials.activate(good)
    assert metadata["currently_valid"] and metadata["pending_csr"] is None
    assert credentials.context().minimum_version==ssl.TLSVersion.TLSv1_3
    assert "PRIVATE KEY" not in json.dumps(metadata)
