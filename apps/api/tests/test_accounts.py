"""Store accounts: a name, a password, and only your own orders."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.domain.passwords import NOBODY, hash_password, password_matches
from resolveflow_api.models import CustomerAccount
from tests.test_agents_case_reads import sessions
from tests.test_demo_shop import client, make_customer, shop  # noqa: F401

PASSWORD = "demo-password-1"
ME = {"mobile": "01012345678"}


def test_passwords_are_salted_hashes() -> None:
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second and PASSWORD not in first
    assert password_matches(PASSWORD, first) and not password_matches("other", first)
    assert not password_matches("", NOBODY)


async def test_signing_up_then_in_brings_the_same_orders_back(
    shop: None,  # noqa: F811
    db_engine: AsyncEngine,
) -> None:
    async with client() as http:
        made = await http.post(
            "/demo/accounts", json={**ME, "name": "Mona  Adel", "password": PASSWORD}
        )
        assert made.status_code == 201, made.text
        mine = {"X-Demo-Customer-Ref": made.json()["customer_ref"]}
        await http.post("/demo/orders", json={"items": [{"sku": "SKU-LAMP"}]}, headers=mine)

        back = await http.post("/demo/login", json={"name": " mona adel ", "password": PASSWORD})
        assert back.status_code == 200 and back.json() == made.json()
        wrong = await http.post("/demo/login", json={"name": "Mona Adel", "password": "nope"})
        nobody = await http.post("/demo/login", json={"name": "Nobody", "password": PASSWORD})
        assert wrong.status_code == nobody.status_code == 401
        assert wrong.json() == nobody.json()  # no hint which names exist
        taken = await http.post(
            "/demo/accounts", json={**ME, "name": "MONA ADEL", "password": PASSWORD}
        )
        assert taken.status_code == 409
        short = await http.post("/demo/accounts", json={**ME, "name": "Ali", "password": "12345"})
        assert short.status_code == 422
    async with sessions(db_engine)() as session:
        stored = (await session.scalars(select(CustomerAccount.password_hash))).all()
    assert len(stored) == 1 and PASSWORD not in stored[0]


async def test_a_customer_from_before_passwords_keeps_their_orders(
    shop: None,  # noqa: F811
) -> None:
    async with client() as http:
        old = (await make_customer(http, "yehia"))["X-Demo-Customer-Ref"]

        async def sign_up(name: str, claim: str) -> str:
            made = await http.post(
                "/demo/accounts", json={**ME, "name": name, "password": PASSWORD, "claim": claim}
            )
            assert made.status_code == 201, made.text
            return str(made.json()["customer_ref"])

        assert await sign_up("Omar", old) != old  # another name cannot take it
        assert await sign_up("Yehia", old) == old
        assert await sign_up("Seeded", "CUST-DEMO-VOICE") != "CUST-DEMO-VOICE"
        # With a password set, nobody else can take it over.
        again = await http.post(
            "/demo/accounts", json={**ME, "name": "yehia", "password": "another-one", "claim": old}
        )
        assert again.status_code == 409
