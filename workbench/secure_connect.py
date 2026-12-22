"""BACnet/SC composition and operator-owned certificate lifecycle.

Private keys stay in the credential directory. Neither profile export nor the
HTTP API returns them. Certificate activation is stopped-runtime-only and swaps
an atomic generation pointer, avoiding partially replaced key/cert pairs.
"""
from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import sys
import uuid
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import WorkbenchError


class SecureConnectConfig(BaseModel):
    model_config=ConfigDict(extra="forbid")
    device_uuid: uuid.UUID
    primary_hub: str = Field(max_length=512)
    failover_hub: str | None = Field(default=None,max_length=512)
    minimum_reconnect: int = Field(default=2,ge=1,le=60)
    maximum_reconnect: int = Field(default=30,ge=1,le=600)
    connect_timeout: int = Field(default=5,ge=1,le=30)
    heartbeat_timeout: int = Field(default=30,ge=1,le=300)

    @field_validator("primary_hub","failover_hub")
    @classmethod
    def hub_uri(cls,value):
        if value is None:return None
        parsed=urlsplit(value)
        if parsed.scheme!="wss" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("BACnet/SC requires wss://literal-IP[:port]/path without credentials or query")
        ip=ipaddress.ip_address(parsed.hostname)
        if ip.is_multicast or ip.is_unspecified or parsed.port==0:
            raise ValueError("Invalid hub address")
        return value

    @model_validator(mode="after")
    def coherent(self):
        if self.minimum_reconnect>self.maximum_reconnect or self.primary_hub==self.failover_hub:
            raise ValueError("Invalid reconnect bounds or duplicate hubs")
        return self


class CertificateInstall(BaseModel):
    model_config=ConfigDict(extra="forbid")
    certificate_pem: str = Field(min_length=100,max_length=16384)
    issuers_pem: str = Field(min_length=100,max_length=65536)
    confirm: str


class Credentials:
    def __init__(self, root: Path | None):
        self.root=Path(root) if root else None

    def directory(self):
        if not self.root:
            raise WorkbenchError("sc_credentials_missing","Configure WORKBENCH_SC_CREDENTIALS_DIR on the host",409)
        if self.root.is_symlink():
            raise WorkbenchError("sc_credentials_invalid","Credential directory must not be a symlink",422)
        return self.root

    def active(self):
        root=self.directory()
        pointer=root/"active.json"
        if pointer.exists():
            if pointer.is_symlink() or pointer.stat().st_size>1024:
                raise ValueError("Invalid credential generation pointer")
            generation=json.loads(pointer.read_text())["generation"]
            if not re.fullmatch(r"generation-[0-9a-f]{24}",generation):
                raise ValueError("Invalid credential generation")
            root=root/generation
        if root.is_symlink():
            raise ValueError("Credential generation must not be a symlink")
        for name in ("cert.pem","key.pem","issuers.pem"):
            path=root/name
            if path.is_symlink() or not path.is_file() or path.stat().st_size>131072:
                raise ValueError("Credential files are missing, linked or oversized")
        return root

    def context(self, server_side=False):
        if sys.version_info<(3,13):
            raise ValueError("BACnet/SC requires Python 3.13+ for direct-issuer verification")
        from cryptography import x509
        from bacpypes3.sc.tls import create_ssl_context
        root=self.active()
        cert=x509.load_pem_x509_certificate((root/"cert.pem").read_bytes())
        now=datetime.now(timezone.utc)
        if not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc:
            raise ValueError("Operational certificate is not currently valid")
        context=create_ssl_context(str(root/"cert.pem"),str(root/"key.pem"),str(root/"issuers.pem"),server_side=server_side)
        context.minimum_version=ssl.TLSVersion.TLSv1_3
        # An operator can supply an issuer-signed CRL alongside the active bundle.
        crl=root/"revocations.pem"
        if crl.exists():
            if crl.is_symlink() or crl.stat().st_size>1048576:
                raise ValueError("Invalid CRL file")
            context.load_verify_locations(cafile=str(crl))
            context.verify_flags |= ssl.VERIFY_CRL_CHECK_LEAF
        return context

    def metadata(self):
        if not self.root:return {"configured":False,"pending_csr":None}
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        pending=self.root/"pending.csr.pem"
        result={"configured":True,"pending_csr":pending.read_text() if pending.is_file() and not pending.is_symlink() and pending.stat().st_size<16384 else None}
        try:
            root=self.active();cert=x509.load_pem_x509_certificate((root/"cert.pem").read_bytes())
            result.update(subject=cert.subject.rfc4514_string(),issuer=cert.issuer.rfc4514_string(),
                          fingerprint_sha256=cert.fingerprint(hashes.SHA256()).hex(),
                          valid_from=cert.not_valid_before_utc.isoformat(),valid_until=cert.not_valid_after_utc.isoformat(),
                          currently_valid=cert.not_valid_before_utc<=datetime.now(timezone.utc)<=cert.not_valid_after_utc,
                          crl_configured=(root/"revocations.pem").exists())
        except (ValueError,FileNotFoundError,KeyError):
            result["currently_valid"]=False
        return result

    @staticmethod
    def _atomic(path,data,mode=0o600):
        temporary=path.with_name("."+path.name+"-"+secrets.token_hex(8))
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,mode)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(data);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,path)
            dfd=os.open(path.parent,os.O_RDONLY)
            try:os.fsync(dfd)
            finally:os.close(dfd)
        finally:
            if temporary.exists():temporary.unlink()

    def csr(self, name: str, device_uuid: uuid.UUID):
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization,hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        root=self.directory();root.mkdir(parents=True,exist_ok=True,mode=0o700)
        if (root/"pending-key.pem").exists():
            raise WorkbenchError("csr_pending","A key/CSR is already pending; inspect it before replacing",409)
        key=ec.generate_private_key(ec.SECP256R1())
        csr=x509.CertificateSigningRequestBuilder().subject_name(x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME,name[:64])])).add_extension(
                x509.SubjectAlternativeName([x509.UniformResourceIdentifier("urn:uuid:"+str(device_uuid))]),critical=False).sign(key,hashes.SHA256())
        self._atomic(root/"pending-key.pem",key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        encoded=csr.public_bytes(serialization.Encoding.PEM)
        self._atomic(root/"pending.csr.pem",encoded)
        return {"csr_pem":encoded.decode(),"algorithm":"ECDSA P-256","private_key_exported":False}

    def activate(self, request: CertificateInstall):
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        root=self.directory();key_path=root/"pending-key.pem"
        if request.confirm!="ACTIVATE" or not key_path.is_file() or key_path.is_symlink():
            raise WorkbenchError("pending_key_required","Create a CSR and confirm ACTIVATE first",409)
        if len(list(root.glob("generation-*")))>=16:
            raise WorkbenchError("certificate_retention_limit","Archive old credential generations on the host first",409)
        key_bytes=key_path.read_bytes()
        key=serialization.load_pem_private_key(key_bytes,password=None)
        cert=x509.load_pem_x509_certificate(request.certificate_pem.encode())
        if key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)!=cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo):
            raise WorkbenchError("certificate_key_mismatch","Certificate does not match the pending CSR key",422)
        generation="generation-"+secrets.token_hex(12);stage=root/generation
        stage.mkdir(mode=0o700)
        try:
            for name,data in {"cert.pem":request.certificate_pem.encode(),"key.pem":key_bytes,"issuers.pem":request.issuers_pem.encode()}.items():
                self._atomic(stage/name,data)
            Credentials(stage).context() # trust, validity and key/certificate match
            self._atomic(root/"active.json",json.dumps({"generation":generation}).encode())
        except BaseException:
            for child in stage.iterdir():child.unlink()
            stage.rmdir()
            raise
        # Activation is committed. A matching old CSR is no longer pending.
        key_path.unlink(missing_ok=True);(root/"pending.csr.pem").unlink(missing_ok=True)
        return self.metadata()


def build_sc_application(cls,profile,credentials: Credentials):
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.local.networkport import NetworkPortObject
    from bacpypes3.pdu import SecureConnectAddress
    if any(os.getenv(key) for key in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")):
        raise WorkbenchError("sc_proxy_not_supported","Unset proxy environment variables for direct SC connections",422)
    config=profile.network.secure_connect
    for uri in [config.primary_hub,config.failover_hub]:
        if uri and profile.network.allowed_networks and not any(ipaddress.ip_address(urlsplit(uri).hostname) in ipaddress.ip_network(cidr)
                           for cidr in profile.network.allowed_networks):
            raise WorkbenchError("hub_destination_denied","Hub address is outside configured allowed networks",403)
    device=DeviceObject(objectIdentifier=("device",profile.device.instance),objectName=profile.device.name,
                        deviceUUID=config.device_uuid.bytes,vendorIdentifier=profile.device.vendor_id)
    port=NetworkPortObject(SecureConnectAddress(profile.network.address),
        objectIdentifier=("network-port",1),objectName="NetworkPort-1",networkNumber=profile.network.network_number,
        scPrimaryHubUri=config.primary_hub,scFailoverHubUri=config.failover_hub or "",
        scMinimumReconnectTime=config.minimum_reconnect,scMaximumReconnectTime=config.maximum_reconnect,
        scConnectWaitTimeout=config.connect_timeout,scDisconnectWaitTimeout=config.connect_timeout,
        scHeartbeatTimeout=config.heartbeat_timeout)
    port._ssl_context=credentials.context()
    return cls.from_object_list([device,port])
