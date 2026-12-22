import base64

import pytest

from stellar_sdk import Account, Network
from stellar_sdk.sep.ed25519_public_key_signer import Ed25519PublicKeySigner
from stellar_sdk.sep.exceptions import InvalidSep10ChallengeError
from stellar_sdk.sep.stellar_web_authentication import (
    _verify_transaction_signatures,
    build_challenge_transaction,
    verify_challenge_transaction_signed_by_client_master_key,
    verify_challenge_transaction_signers,
    verify_challenge_transaction_threshold,
)
from stellar_sdk.transaction_builder import TransactionBuilder
from stellar_sdk.transaction_envelope import TransactionEnvelope
from tests.helpers import deterministic_keypair


class TestVerifySignersAndThreshold:
    def test_verify_transaction_signatures(self, frozen_web_auth):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)
        signers = [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 3),
            Ed25519PublicKeySigner(deterministic_keypair("extra-2").public_key, 4),
        ]
        signers_found = _verify_transaction_signatures(transaction, signers)
        assert signers_found == [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 3),
        ]

    def test_verify_transaction_signatures_raise_no_signature(self, frozen_web_auth):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"
        now = frozen_web_auth
        nonce = bytes(48)
        nonce_encoded = base64.b64encode(nonce)
        server_account = Account(server_kp.public_key, -1)
        challenge_te = (
            TransactionBuilder(server_account, network_passphrase, 100)
            .append_manage_data_op(
                data_name=f"{home_domain} auth",
                data_value=nonce_encoded,
                source=client_kp.public_key,
            )
            .append_manage_data_op(
                data_name="web_auth_domain",
                data_value=web_auth_domain,
                source=server_account.account,
            )
            .add_time_bounds(now, now + 900)
            .build()
        )

        signers = []
        with pytest.raises(
            InvalidSep10ChallengeError, match=r"Transaction has no signatures."
        ):
            _verify_transaction_signatures(challenge_te, signers)

    def test_verify_challenge_transaction_signers(self, frozen_web_auth):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
            Ed25519PublicKeySigner(deterministic_keypair("extra-3").public_key, 255),
        ]
        signers_found = verify_challenge_transaction_signers(
            challenge_tx,
            server_kp.public_key,
            home_domain,
            web_auth_domain,
            network_passphrase,
            signers,
        )
        assert signers_found == [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
        ]

    def test_verify_challenge_transaction_signers_raise_no_signers(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)

        challenge_tx = transaction.to_xdr()
        signers = []

        with pytest.raises(InvalidSep10ChallengeError, match=r"No signers provided."):
            verify_challenge_transaction_signers(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
                signers,
            )

    def test_verify_challenge_transaction_signers_raise_no_client_signer_found(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(deterministic_keypair("extra-4").public_key, 1),
            Ed25519PublicKeySigner(deterministic_keypair("extra-5").public_key, 2),
            Ed25519PublicKeySigner(deterministic_keypair("extra-6").public_key, 4),
        ]

        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction not signed by any client signer.",
        ):
            verify_challenge_transaction_signers(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
                signers,
            )

    def test_verify_challenge_transaction_signers_raise_no_server_signature(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.signatures = []
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
            Ed25519PublicKeySigner(deterministic_keypair("extra-7").public_key, 255),
        ]
        with pytest.raises(
            InvalidSep10ChallengeError,
            match=f"Transaction not signed by server: {server_kp.public_key}.",
        ):
            verify_challenge_transaction_signers(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
                signers,
            )

    def test_verify_challenge_transaction_signers_raise_unrecognized_signatures(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        client_kp_unrecognized = deterministic_keypair("client-unrecognized")

        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)
        transaction.sign(client_kp_unrecognized)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
            Ed25519PublicKeySigner(deterministic_keypair("extra-8").public_key, 255),
        ]
        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction has unrecognized signatures.",
        ):
            verify_challenge_transaction_signers(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
                signers,
            )

    @pytest.mark.parametrize("duplicated", [False, True])
    def test_verify_challenge_transaction_signers_ignores_server_signer(
        self, frozen_web_auth, duplicated
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client-a")
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain="example.com",
            web_auth_domain="auth.example.com",
            network_passphrase=network_passphrase,
        )
        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp)
        if duplicated:
            transaction.signatures.append(transaction.signatures[0])
        client_signer = Ed25519PublicKeySigner(client_kp.public_key, 1)

        def verify():
            return verify_challenge_transaction_signers(
                transaction.to_xdr(),
                server_kp.public_key,
                "example.com",
                "auth.example.com",
                network_passphrase,
                [client_signer, Ed25519PublicKeySigner(server_kp.public_key, 1)],
            )

        if duplicated:
            with pytest.raises(
                InvalidSep10ChallengeError, match="unrecognized signatures"
            ):
                verify()
        else:
            assert verify() == [client_signer]

    @pytest.mark.parametrize("client_domain", [False, True])
    def test_verify_challenge_transaction_signers_counts_a_key_once(
        self, frozen_web_auth, client_domain
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client-a")
        domain_kp = deterministic_keypair("client-domain")
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain="example.com",
            web_auth_domain="auth.example.com",
            network_passphrase=network_passphrase,
            client_domain="client.example.com" if client_domain else None,
            client_signing_key=domain_kp.public_key if client_domain else None,
        )
        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp)
        if client_domain:
            transaction.sign(domain_kp)
        # The key is listed twice: by the caller, or as the client domain's key too.
        repeated = domain_kp if client_domain else client_kp
        client_signer = Ed25519PublicKeySigner(client_kp.public_key, 1)
        signers = [client_signer, Ed25519PublicKeySigner(repeated.public_key, 1)]

        def verify():
            return verify_challenge_transaction_signers(
                transaction.to_xdr(),
                server_kp.public_key,
                "example.com",
                "auth.example.com",
                network_passphrase,
                signers,
            )

        assert verify() == [client_signer]
        transaction.signatures.append(transaction.signatures[-1])
        with pytest.raises(InvalidSep10ChallengeError, match="unrecognized signatures"):
            verify()

    def test_verify_challenge_transaction_signers_accepts_client_domain_operation(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        client_domain_kp = deterministic_keypair("client-domain")

        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"
        client_domain = "client.domain.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain=home_domain,
            client_domain=client_domain,
            client_signing_key=client_domain_kp.public_key,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp)
        transaction.sign(client_domain_kp)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp.public_key, 1),
        ]

        # The client-domain signature is accepted but is not a client signer,
        # so only the client key comes back.
        assert verify_challenge_transaction_signers(
            challenge_tx,
            server_kp.public_key,
            home_domain,
            web_auth_domain,
            network_passphrase,
            signers,
        ) == [Ed25519PublicKeySigner(client_kp.public_key, 1)]

    def test_verify_challenge_transaction_signers_accepts_client_domain_operation_include_client_domain_signer(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        client_domain_kp = deterministic_keypair("client-domain")

        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"
        client_domain = "client.domain.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain=home_domain,
            client_domain=client_domain,
            client_signing_key=client_domain_kp.public_key,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp)
        transaction.sign(client_domain_kp)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp.public_key, 1),
            Ed25519PublicKeySigner(client_domain_kp.public_key, 1),
        ]

        # Listing the client-domain key as a signer does not make it count as
        # one: the client-domain signature is consumed by the client-domain
        # operation check.
        assert verify_challenge_transaction_signers(
            challenge_tx,
            server_kp.public_key,
            home_domain,
            web_auth_domain,
            network_passphrase,
            signers,
        ) == [Ed25519PublicKeySigner(client_kp.public_key, 1)]

    def test_verify_challenge_transaction_signers_rejects_client_domain_operation(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        client_domain_kp = deterministic_keypair("client-domain")

        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"
        client_domain = "client.domain.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain=home_domain,
            client_domain=client_domain,
            client_signing_key=client_domain_kp.public_key,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp)

        challenge_tx = transaction.to_xdr()
        signers = [Ed25519PublicKeySigner(client_kp.public_key, 1)]

        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction not signed by the source account of the 'client_domain' ManageData operation",
        ):
            verify_challenge_transaction_signers(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
                signers,
            )

    def test_verify_challenge_transaction_signed_by_client(self, frozen_web_auth):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp)

        challenge_tx = transaction.to_xdr()

        assert (
            verify_challenge_transaction_signed_by_client_master_key(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
            )
            is None
        )

    def test_verify_challenge_transaction_signed_by_client_raise_not_signed(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        challenge_tx = transaction.to_xdr()

        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction not signed by any client signer.",
        ):
            verify_challenge_transaction_signed_by_client_master_key(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
            )

    def test_verify_challenge_transaction_threshold(self, frozen_web_auth):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
            Ed25519PublicKeySigner(deterministic_keypair("extra-9").public_key, 255),
        ]
        med_threshold = 7
        signers_found = verify_challenge_transaction_threshold(
            challenge_tx,
            server_kp.public_key,
            home_domain,
            web_auth_domain,
            network_passphrase,
            med_threshold,
            signers,
        )
        assert signers_found == [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
        ]

    def test_verify_challenge_transaction_threshold_raise_not_meet_threshold(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_b = deterministic_keypair("client-b")
        client_kp_c = deterministic_keypair("client-c")
        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_b)
        transaction.sign(client_kp_c)

        challenge_tx = transaction.to_xdr()
        signers = [
            Ed25519PublicKeySigner(client_kp_a.public_key, 1),
            Ed25519PublicKeySigner(client_kp_b.public_key, 2),
            Ed25519PublicKeySigner(client_kp_c.public_key, 4),
            Ed25519PublicKeySigner(deterministic_keypair("extra-10").public_key, 255),
        ]
        med_threshold = 10
        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"signers with weight 7 do not meet threshold 10.",
        ):
            verify_challenge_transaction_threshold(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
                med_threshold,
                signers,
            )

    @staticmethod
    def _signed_challenge(server_kp, client_kp, *signer_kps):
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp.public_key,
            home_domain="example.com",
            web_auth_domain="auth.example.com",
            network_passphrase=network_passphrase,
            timeout=600,
        )
        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        for signer_kp in signer_kps:
            transaction.sign(signer_kp)
        return transaction.to_xdr()

    @staticmethod
    def _verify_threshold(challenge_tx, server_kp, threshold, signers):
        return verify_challenge_transaction_threshold(
            challenge_tx,
            server_kp.public_key,
            "example.com",
            "auth.example.com",
            Network.PUBLIC_NETWORK_PASSPHRASE,
            threshold,
            signers,
        )

    def test_verify_challenge_transaction_threshold_ignores_zero_weight_signer(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        new_signer_kp = deterministic_keypair("new-signer")
        # The master key was disabled by setting its weight to 0; Horizon still
        # lists it.
        signers = [
            Ed25519PublicKeySigner(client_kp.public_key, 0),
            Ed25519PublicKeySigner(new_signer_kp.public_key, 1),
        ]

        signed_by_disabled_key = self._signed_challenge(server_kp, client_kp, client_kp)
        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction not signed by any client signer.",
        ):
            self._verify_threshold(signed_by_disabled_key, server_kp, 0, signers)

        signed_by_both = self._signed_challenge(
            server_kp, client_kp, new_signer_kp, client_kp
        )
        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction has unrecognized signatures.",
        ):
            self._verify_threshold(signed_by_both, server_kp, 0, signers)

        signed_by_new_signer = self._signed_challenge(
            server_kp, client_kp, new_signer_kp
        )
        for threshold in (0, 1):
            assert self._verify_threshold(
                signed_by_new_signer, server_kp, threshold, signers
            ) == [Ed25519PublicKeySigner(new_signer_kp.public_key, 1)]

    def test_verify_challenge_transaction_threshold_all_signers_zero_weight(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp = deterministic_keypair("client")
        signed = self._signed_challenge(server_kp, client_kp, client_kp)

        # Ed25519PublicKeySigner's weight defaults to 0.
        for signers in (
            [Ed25519PublicKeySigner(client_kp.public_key, 0)],
            [Ed25519PublicKeySigner(client_kp.public_key)],
        ):
            with pytest.raises(
                InvalidSep10ChallengeError, match=r"No signers provided."
            ):
                self._verify_threshold(signed, server_kp, 0, signers)

    def test_verify_challenge_transaction_signed_by_client_master_key_raise_unrecognized_signatures(
        self, frozen_web_auth
    ):
        server_kp = deterministic_keypair("server")
        client_kp_a = deterministic_keypair("client-a")
        client_kp_unrecognized = deterministic_keypair("client-unrecognized")

        timeout = 600
        network_passphrase = Network.PUBLIC_NETWORK_PASSPHRASE
        home_domain = "example.com"
        web_auth_domain = "auth.example.com"

        challenge = build_challenge_transaction(
            server_secret=server_kp.secret,
            client_account_id=client_kp_a.public_key,
            home_domain=home_domain,
            web_auth_domain=web_auth_domain,
            network_passphrase=network_passphrase,
            timeout=timeout,
        )

        transaction = TransactionEnvelope.from_xdr(challenge, network_passphrase)
        transaction.sign(client_kp_a)
        transaction.sign(client_kp_unrecognized)

        challenge_tx = transaction.to_xdr()
        with pytest.raises(
            InvalidSep10ChallengeError,
            match=r"Transaction has unrecognized signatures.",
        ):
            verify_challenge_transaction_signed_by_client_master_key(
                challenge_tx,
                server_kp.public_key,
                home_domain,
                web_auth_domain,
                network_passphrase,
            )
