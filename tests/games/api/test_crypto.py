import base64
import gzip
import json

import pytest

from games.api.crypto import Cipher, CryptoError, random_iv
from tests.fakes import aes_ecb

KEY = b"0123456789abcdef0123456789abcdef"
cipher = Cipher(KEY)


def test_the_key_must_be_an_aes_size():
    for size in (16, 24, 32):
        Cipher(b"k" * size)
    with pytest.raises(CryptoError):
        Cipher(b"short")


def test_server_bodies_round_trip_through_base64_cbc():
    iv = random_iv()
    assert len(iv) == 16 and iv.isalpha() and iv.isupper()
    text = cipher.encrypt_cbc('{"class":"Platform"}', iv)
    assert base64.b64decode(text)  # it is base64
    assert cipher.decrypt_cbc(text, iv) == b'{"class":"Platform"}'
    assert cipher.decrypt_cbc(text, iv.encode()) == b'{"class":"Platform"}'
    with pytest.raises(CryptoError):
        cipher.encrypt_cbc("x", "short")  # the IV must be 16 bytes
    with pytest.raises(CryptoError):
        cipher.decrypt_cbc("!!not base64!!", iv)
    with pytest.raises(CryptoError):
        cipher.decrypt_cbc(
            base64.b64encode(b"x" * 16), "ABCDEFGHIJKLMNOP"
        )  # bad padding (a fixed IV: a random one is valid by chance 1 in 256)


def test_binary_bodies_carry_their_iv_in_front():
    sealed = cipher.seal(b"hello")
    assert len(sealed) == 32 and cipher.unseal(sealed) == b"hello"
    assert cipher.seal(b"hello") != sealed  # a fresh IV every time
    assert cipher.unseal(cipher.seal(b"")) == b""
    for bad in (b"", b"x" * 31, b"x" * 33, b"x" * 48):
        with pytest.raises(CryptoError):
            cipher.unseal(bad)
    # Another key cannot read it.
    with pytest.raises(CryptoError):
        Cipher(b"z" * 32).unseal(cipher.seal(b"hello" * 10))


def table_bytes(items, key=KEY):
    return gzip.compress(base64.b64encode(aes_ecb(key, json.dumps(items).encode())))


def test_a_data_table_is_gzip_of_base64_of_ecb_and_keyed_by_code():
    items = [{"code": 5, "name": "a"}, {"code": 7, "name": "b"}]
    assert cipher.decode_table(table_bytes(items)) == {"5": items[0], "7": items[1]}


def test_bad_tables_are_crypto_errors():
    for content in (
        b"not gzip",
        gzip.compress(b"not base64 !!"),
        table_bytes([{"name": "no code"}]),
        table_bytes({"not": "a list"}),
        table_bytes([{"code": 1}], key=b"z" * 32),
    ):
        with pytest.raises(CryptoError):
            cipher.decode_table(content)


# NIST SP 800-38A, AES-128 (F.1.1 ECB, F.2.1 CBC), first block: an answer that comes
# from neither this code nor the library it uses.
NIST_KEY = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
NIST_PLAIN = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
NIST_IV = bytes.fromhex("000102030405060708090a0b0c0d0e0f")


def test_cbc_matches_the_nist_test_vector():
    sealed = Cipher(NIST_KEY).encrypt_cbc(NIST_PLAIN, NIST_IV)
    first = base64.b64decode(sealed)[:16]  # a padding block follows
    assert first == bytes.fromhex("7649abac8119b246cee98e9b12e9197d")
    assert Cipher(NIST_KEY).decrypt_cbc(sealed, NIST_IV) == NIST_PLAIN


def test_ecb_matches_the_nist_test_vector():
    encrypted = aes_ecb(NIST_KEY, NIST_PLAIN)
    assert encrypted[:16] == bytes.fromhex("3ad77bb40d7a3660a89ecaf32466ef97")
    assert Cipher(NIST_KEY).decrypt_ecb(base64.b64encode(encrypted)) == NIST_PLAIN


def test_all_three_aes_key_sizes_round_trip():
    for size in (16, 24, 32):
        key = Cipher(b"k" * size)
        assert key.unseal(key.seal(b"data" * 9)) == b"data" * 9
