"""Dedicated transport for the isolated real-account candidate."""
from functools import partial
from hashlib import sha256
from http.client import HTTPSConnection
import ssl
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from .tinvest_readonly import BASE_URL, MARKET_READS, BrokerScopeError, NoRedirect

ROOT_SHA256 = 'd26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31'
CRL_SHA256 = 'a28cb0fc844e3c41c5191027e8ef53c4697442b96cab9874359ba1a66429e319'
LEAF_SHA256 = '224f058d127bc08f783fb9bf893e9d2540907da037a5db996a4dcb6f2d062399'
HOST = 'invest-public-api.tbank.ru'
ACCOUNTS_URL = BASE_URL + 'UsersService/GetAccounts'
ALLOWED_URLS = frozenset((ACCOUNTS_URL, *(BASE_URL + 'OperationsService/' + name
    for name in ('GetPortfolio', 'GetPositions', 'GetOperationsByCursor','GetWithdrawLimits'))))


def root_only_context(pem, crls):
    if (len(pem) > 8192 or pem.count(b'-----BEGIN CERTIFICATE-----') != 1
            or pem.count(b'-----END CERTIFICATE-----') != 1):
        raise ValueError('Expected one audited root certificate')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cadata=pem.decode('ascii'))
    if [sha256(cert).hexdigest() for cert in context.get_ca_certs(binary_form=True)] != [ROOT_SHA256]:
        raise ValueError('Root certificate differs from the audited certificate')
    if len(crls) > 16384 or sha256(crls).hexdigest() != CRL_SHA256:
        raise ValueError('CRL bundle differs from the audited bundle')
    # OpenSSL loads CRLs through a file. Only the verified public bytes enter it.
    with NamedTemporaryFile(suffix='.pem', delete_on_close=False) as bundle:
        bundle.write(crls)
        bundle.close()
        context.load_verify_locations(cafile=bundle.name)
    if context.cert_store_stats() != {'x509': 1, 'x509_ca': 1, 'crl': 2}:
        raise ValueError('Expected exactly one trust anchor and two CRLs')
    context.verify_flags |= ssl.VERIFY_CRL_CHECK_CHAIN
    return context


class PinnedConnection(HTTPSConnection):
    def __init__(self, *args, route=None, **kwargs):
        super().__init__(*args, **kwargs)
        if route is not None:
            self._create_connection = partial(route.connect, host=HOST)

    def connect(self):
        super().connect()
        if sha256(self.sock.getpeercert(binary_form=True)).hexdigest() != LEAF_SHA256:
            self.close()
            raise ssl.SSLCertVerificationError('Broker certificate differs from the audited certificate')


class PinnedHTTPSHandler(HTTPSHandler):
    def __init__(self, *, context, route):
        super().__init__(context=context)
        self._connection = partial(PinnedConnection, route=route)

    def https_open(self, request):
        return self.do_open(self._connection, request, context=self._context)


class CandidateTransport:
    def __init__(self, pem, crls, *, route=None, market_quotes=False):
        if route is not None:
            route.validate()
        self._opener = build_opener(ProxyHandler({}), NoRedirect(),
                                    PinnedHTTPSHandler(context=root_only_context(pem, crls), route=route))
        self._allowed_urls = ALLOWED_URLS | ({BASE_URL + method for method in MARKET_READS} if market_quotes else set())

    def open(self, request, *, timeout):
        if (request.full_url not in self._allowed_urls or request.get_method() != 'POST'
                or request.host != HOST):
            raise BrokerScopeError('Request is outside the audited broker endpoint')
        return self._opener.open(request, timeout=timeout)

    def preflight(self):
        request = Request(ACCOUNTS_URL, b'{}', method='POST',
                          headers={'Content-Type': 'application/json'})
        try:
            with self.open(request, timeout=12):
                return False
        except HTTPError as error:
            error.close()
            return error.code == 401
