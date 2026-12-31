from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
import requests
from requests.exceptions import SSLError
from zeep.cache import InMemoryCache

from django_afip.clients import get_client
from django_afip.clients import get_or_create_transport

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_django.fixtures import SettingsWrapper


@pytest.mark.live
def test_services_are_cached() -> None:
    service1 = get_client("wsfe", False)
    with patch.dict("django_afip.clients.WSDLS", values={}, clear=True):
        service2 = get_client("wsfe", False)

    assert service1 is service2


def test_inexisting_service() -> None:
    with pytest.raises(ValueError, match="Unknown service name, nonexistant"):
        get_client("nonexistant", False)


@pytest.mark.live
def test_insecure_dh_hack_required() -> None:
    with pytest.raises(SSLError, match="SSL: DH_KEY_TOO_SMALL\\] dh key too small"):
        requests.get("https://servicios1.afip.gov.ar/wsfev1/service.asmx?WSDL")


@pytest.mark.parametrize("timeout", [None, 8.5])
def test_soap_operation_timeout(
    settings: SettingsWrapper, tmp_path: Path, timeout: float | None
) -> None:
    """A real Zeep operation uses the configured requests timeout."""
    # Load a synthetic WSDL from disk; never request an AFIP service.
    wsdl = tmp_path / "ping.wsdl"
    wsdl.write_text(
        """<definitions xmlns="http://schemas.xmlsoap.org/wsdl/"
            xmlns:tns="urn:timeout-test"
            xmlns:xsd="http://www.w3.org/2001/XMLSchema"
            xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/"
            targetNamespace="urn:timeout-test">
          <types>
            <xsd:schema targetNamespace="urn:timeout-test">
              <xsd:element name="Ping" type="xsd:string"/>
              <xsd:element name="Pong" type="xsd:string"/>
            </xsd:schema>
          </types>
          <message name="PingInput"><part name="body" element="tns:Ping"/></message>
          <message name="PingOutput"><part name="body" element="tns:Pong"/></message>
          <portType name="PingPortType">
            <operation name="Ping">
              <input message="tns:PingInput"/>
              <output message="tns:PingOutput"/>
            </operation>
          </portType>
          <binding name="PingBinding" type="tns:PingPortType">
            <soap:binding style="document"
                          transport="http://schemas.xmlsoap.org/soap/http"/>
            <operation name="Ping">
              <soap:operation soapAction="urn:ping"/>
              <input><soap:body use="literal"/></input>
              <output><soap:body use="literal"/></output>
            </operation>
          </binding>
          <service name="PingService">
            <port name="PingPort" binding="tns:PingBinding">
              <soap:address location="https://example.test/soap"/>
            </port>
          </service>
        </definitions>""",
        encoding="utf-8",
    )

    if timeout is not None:
        settings.AFIP_OPERATION_TIMEOUT = timeout
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/xml; charset=utf-8"
    response._content = b"""
    <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
      <soap:Body><Pong xmlns="urn:timeout-test">pong</Pong></soap:Body>
    </soap:Envelope>"""
    get_client.cache_clear()
    get_or_create_transport.cache_clear()
    try:
        with (
            patch.dict(
                "django_afip.clients.WSDLS",
                {"production": {"ping": wsdl.as_uri()}, "sandbox": {}},
                clear=True,
            ),
            patch("django_afip.clients.SqliteCache", return_value=InMemoryCache()),
            patch.object(requests.Session, "post", return_value=response) as post,
        ):
            client = get_client("ping")
            assert client.service.Ping("ping") == "pong"
            post.assert_called_once()
            assert post.call_args.kwargs["timeout"] == timeout
    finally:
        get_client.cache_clear()
        get_or_create_transport.cache_clear()
