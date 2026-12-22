"""This file contains constants, functions and classes used internally by this SDK.
They may change at any time, so please do not use them directly.
"""

import hashlib
import re
from collections.abc import Sequence
from decimal import (
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    Inexact,
    InvalidOperation,
    Overflow,
    localcontext,
)
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import xdr as stellar_xdr
from .address import Address, AddressType
from .exceptions import Ed25519PublicKeyInvalidError, NoApproximationError
from .strkey import StrKey

if TYPE_CHECKING:
    from .asset import Asset

MUXED_ACCOUNT_STARTING_LETTER: str = "M"
ED25519_PUBLIC_KEY_STARTING_LETTER: str = "G"
_LOWER_LIMIT = "0"
_UPPER_LIMIT = "922337203685.4775807"
_EXPONENT = 7
_ONE = Decimal(10**7)
# Amounts and prices are computed in this context, which is Python's default one,
# instead of the caller's. An application may lower its own precision below the 19
# digits an amount can have, which used to round amounts without an error.
_DECIMAL_CONTEXT = Context(
    prec=28,
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def best_rational_approximation(x) -> dict[str, int]:
    try:
        with localcontext(_DECIMAL_CONTEXT):
            return _best_rational_approximation(Decimal(x))
    except InvalidOperation as e:
        raise ValueError(f"Value of '{x}' is not a number.") from e


def _best_rational_approximation(x: Decimal) -> dict[str, int]:
    int32_max = Decimal(2147483647)
    fractions = [[Decimal(0), Decimal(1)], [Decimal(1), Decimal(0)]]
    i = 2
    while True:
        if x > int32_max:
            break
        a = x.to_integral_exact(rounding=ROUND_FLOOR)
        f = x - a
        h = a * fractions[i - 1][0] + fractions[i - 2][0]
        k = a * fractions[i - 1][1] + fractions[i - 2][1]
        if h > int32_max or k > int32_max:
            break
        fractions.append([h, k])
        if f.is_zero():
            break
        x = 1 / f
        i = i + 1
    n = fractions[len(fractions) - 1][0]
    d = fractions[len(fractions) - 1][1]
    if n.is_zero() or d.is_zero():
        raise NoApproximationError("Couldn't find approximation.")
    return {"n": int(n), "d": int(d)}


def hex_to_bytes(hex_string: str | bytes) -> bytes:
    if isinstance(hex_string, str):
        return bytes.fromhex(hex_string)
    return hex_string


def convert_assets_to_horizon_param(assets: Sequence["Asset"]) -> str:
    assets_string = []
    for asset in assets:
        if asset.is_native():
            assets_string.append(asset.type)
        else:
            assets_string.append(f"{asset.code}:{asset.issuer}")
    return ",".join(assets_string)


def urljoin_with_query(base: str, path: str | None) -> str:
    split_url = urlsplit(base)
    query = split_url.query
    real_path = split_url.path
    if path:
        if not real_path.endswith("/"):
            real_path += "/"
        real_path = urljoin(real_path, path)
    url = urlunsplit(
        (split_url.scheme, split_url.netloc, real_path, query, split_url.fragment)
    )
    return url


def is_valid_hash(data: str) -> bool:
    if not data:
        return False
    return bool(re.fullmatch(r"[0-9a-fA-F]{64}", data))


def raise_if_not_valid_ed25519_public_key(value: str, argument_name: str) -> None:
    try:
        StrKey.decode_ed25519_public_key(value)
    except Exception as e:
        raise Ed25519PublicKeyInvalidError(
            f'Value of argument "{argument_name}" is not a valid ed25519 public key: {value}'
        ) from e


def raise_if_not_valid_amount(value: str, argument_name: str) -> None:
    try:
        amount = Decimal(value)
    except InvalidOperation as e:
        raise ValueError(
            f'Value of argument "{argument_name}" is not a number: {value}'
        ) from e
    exponent = amount.as_tuple().exponent
    # Only a negative exponent is decimal places: 1E+8 is a whole number.
    if not isinstance(exponent, int) or exponent < -_EXPONENT:
        raise ValueError(
            f'Value of argument "{argument_name}" must have at most 7 digits after the decimal: {amount}'
        )
    if amount < Decimal(_LOWER_LIMIT) or amount > Decimal(_UPPER_LIMIT):
        raise ValueError(
            f'Value of argument "{argument_name}" must represent a positive number '
            f"and the max valid value is {_UPPER_LIMIT}: {amount}"
        )


def raise_if_not_valid_offer_id(value: int, argument_name: str) -> None:
    # stellar-core rejects a negative offer ID as malformed, and an Int64 cannot
    # hold more than 2**63 - 1; anything else would be written modulo 2**64.
    if not 0 <= value <= 2**63 - 1:
        raise ValueError(
            f'Value of argument "{argument_name}" must be an integer between 0 and 2**63 - 1: {value}'
        )


def raise_if_not_valid_hash(value: str, argument_name: str) -> None:
    if not is_valid_hash(value):
        raise ValueError(
            f'Value of argument "{argument_name}" is not a valid hash: {value}'
        )


def raise_if_not_valid_balance_id(value: str, argument_name: str) -> None:
    if len(value) != 72 or value[:8] != "00000000" or not is_valid_hash(value[8:]):
        raise ValueError(
            f'Value of argument "{argument_name}" is not a valid balance id: {value}'
        )


def build_contract_executable_external_ref(
    owner: Address | str, tag: str | bytes
) -> stellar_xdr.ContractExecutableExternalRef:
    """Build a CAP-85 external executable reference from an owner address and a tag.

    Only a contract can hold the persistent tag entry that names the Wasm, so any
    other kind of owner is rejected here rather than on-chain.
    """
    if isinstance(owner, str):
        owner = Address(owner)
    if owner.type != AddressType.CONTRACT:
        raise ValueError(
            f'Value of argument "owner" must be a contract address: {owner.address}'
        )
    if isinstance(tag, str):
        tag = tag.encode("utf-8")
    return stellar_xdr.ContractExecutableExternalRef(
        executable_owner=owner.to_xdr_sc_address(),
        tag=stellar_xdr.SCString(tag),
    )


def external_ref_owner_address(
    external_ref: stellar_xdr.ContractExecutableExternalRef,
) -> Address:
    """Return the owner of a CAP-85 external executable reference, rejecting a non-contract owner."""
    owner = Address.from_xdr_sc_address(external_ref.executable_owner)
    if owner.type != AddressType.CONTRACT:
        raise ValueError(
            f"External executable owner {owner.address} is not a contract, "
            f"so it cannot hold the tag entry that names the Wasm."
        )
    return owner


def to_xdr_amount(value: str | Decimal) -> int:
    """Converts an amount to the appropriate value to send over the network
    as a part of an XDR object.

    Each asset amount is encoded as a signed 64-bit integer in the XDR
    structures. An asset amount unit (that which is seen by end users) is
    scaled down by a factor of ten million (10,000,000) to arrive at the
    native 64-bit integer representation. For example, the integer amount
    value 25,123,456 equals 2.5123456 units of the asset. This scaling
    allows for seven decimal places of precision in human-friendly amount
    units.

    This static method correctly multiplies the value by the scaling factor
    in order to come to the integer value used in XDR structures.

    See `Stellar's documentation on Asset Precision
    <https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/assets#amount-precision>`_
    for more information.

    :param value: The amount to convert to an integer for XDR
        serialization.

    """
    with localcontext(_DECIMAL_CONTEXT) as context:
        # An amount is a whole number of stroops. Rounding any digit of it away is
        # an error, in the product too, which holds no more than 28 digits.
        context.traps[Inexact] = True
        try:
            amount = Decimal(value)
        except InvalidOperation as e:
            raise ValueError(f"Value of '{value}' is not a number.") from e
        if not amount.is_finite():
            raise ValueError(f"Value of '{value}' is not a number.")
        if amount < 0 or amount > Decimal(_UPPER_LIMIT):
            raise ValueError(
                f"Value of '{value}' must represent a positive number "
                f"and the max valid value is {_UPPER_LIMIT}."
            )
        try:
            return int((amount * _ONE).to_integral_exact())
        except Inexact as e:
            raise ValueError(
                f"Value of '{value}' must have at most 7 digits after the decimal."
            ) from e


def from_xdr_amount(value: int) -> str:
    """Converts a str amount from an XDR amount object

    :param value: The amount to convert to a string from an XDR int64
        amount.

    """
    with localcontext(_DECIMAL_CONTEXT):
        return format(Decimal(value) / _ONE, "f")
