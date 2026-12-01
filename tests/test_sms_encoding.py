import asyncio
from unittest.mock import AsyncMock

import pytest

from sim7600_gateway.config import ModemConfig
from sim7600_gateway.modem.pdu import (
    SmsEncodingError,
    _pack_7bit,
    build_deliver,
    gsm7_septets,
    parse_deliver,
)
from sim7600_gateway.modem.sim7600 import Sim7600

NUMBER = "+79990000000"
TEXT = "Привет, Афина ✓"


@pytest.mark.parametrize("dcs", [0x00, 0x04, 0x08])
def test_cyrillic_sms_with_native_and_mislabeled_alphabet(dcs):
    pdu = bytearray.fromhex(build_deliver(NUMBER, TEXT))
    pdu[4 + (pdu[2] + 1) // 2 + 1] = dcs
    assert parse_deliver(pdu.hex()).text == TEXT


def test_alphanumeric_sender_does_not_shift_data_coding_field():
    number_pdu = bytes.fromhex(build_deliver(NUMBER, TEXT, smsc=NUMBER))
    start = 1 + number_pdu[0]
    end = start + 3 + (number_pdu[start + 1] + 1) // 2
    chars = gsm7_septets("BANK INFO")
    address = bytes([(len(chars) * 7 + 3) // 4, 0xD0]) + _pack_7bit(chars)
    sms = parse_deliver((number_pdu[:start + 1] + address + number_pdu[end:]).hex())
    assert (sms.sender, sms.text) == ("BANK INFO", TEXT)


@pytest.mark.parametrize("text", ["Cafe", "Code: 123456", "00410042", "12345678"])
def test_plain_text_and_codes_are_preserved(text):
    assert parse_deliver(build_deliver(NUMBER, text)).text == text


def test_encoded_hex_decodes_only_after_all_parts():
    async def verify():
        modem = Sim7600(ModemConfig(), AsyncMock())
        emit = AsyncMock()
        modem._emit = emit
        payload = TEXT.encode("utf-16-be").hex()
        first = parse_deliver(build_deliver(NUMBER, payload[:13], concat=(21, 2, 1)))
        second = parse_deliver(build_deliver(NUMBER, payload[13:], concat=(21, 2, 2)))
        await modem._deliver_sms(second)
        emit.assert_not_awaited()
        await modem._deliver_sms(first)
        assert emit.await_args.args[0] == "sms.incoming"
        assert emit.await_args.args[1]["text"] == TEXT

    asyncio.run(verify())


def test_truncated_pdu_has_domain_error():
    with pytest.raises(SmsEncodingError):
        parse_deliver("0004")
