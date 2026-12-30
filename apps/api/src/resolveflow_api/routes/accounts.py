"""Store accounts of the demo shop: a name and a password, so each customer sees only their orders.

Development and test only, like the rest of the demo shop. Signing in returns the customer
reference that the store then sends with each request; it is random and never shown to others.
There is no password reset and no limit on tries, so this is not sign-in for a public site.
"""

import asyncio
import secrets
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.domain.passwords import NOBODY, hash_password, password_matches
from resolveflow_api.models import Customer, CustomerAccount
from resolveflow_api.routes.complaints import Clock, complaint_session
from resolveflow_api.routes.demo import CustomerOut

router = APIRouter(prefix="/demo", tags=["demo"])
Session = Annotated[AsyncSession, Depends(complaint_session)]
AccountName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AccountName
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class SignUp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AccountName
    password: Annotated[SecretStr, Field(min_length=6, max_length=128)]
    language: Literal["ar", "en"] = "ar"
    # A customer made in this browser before accounts had passwords, to keep their orders.
    claim: Annotated[str, StringConstraints(min_length=1, max_length=40)] | None = None


def login_name(name: str) -> str:
    """One account per name, however it is spaced or capitalized."""
    return " ".join(name.casefold().split())


async def unclaimed(session: AsyncSession, customer_ref: str, login: str) -> Customer | None:
    """The customer with this reference, if they have this name and no password yet."""
    customer = await session.scalar(
        select(Customer)
        .outerjoin(CustomerAccount, CustomerAccount.customer_id == Customer.id)
        .where(Customer.external_ref == customer_ref, CustomerAccount.customer_id.is_(None))
    )
    # Seeded and test customers are shared; only ones made in the store can be taken.
    if customer is None or not customer.external_ref.startswith("WEB-"):
        return None
    return customer if login_name(customer.name) == login else None


@router.post("/accounts", status_code=201)
async def sign_up(body: SignUp, session: Session, now: Clock) -> CustomerOut:
    login = login_name(body.name)
    hashed = await asyncio.to_thread(hash_password, body.password.get_secret_value())
    try:
        async with session.begin():
            customer = await unclaimed(session, body.claim, login) if body.claim else None
            if customer is None:
                customer = Customer(
                    id=uuid4(),
                    external_ref=f"WEB-{secrets.token_hex(5).upper()}",
                    name=body.name,
                    language=body.language,
                    phone_masked="+20 *** *** 0000",
                    created_at=now,
                )
                session.add(customer)
                await session.flush()
            session.add(
                CustomerAccount(
                    customer_id=customer.id,
                    login_name=login,
                    password_hash=hashed,
                    created_at=now,
                )
            )
            await session.flush()
            return CustomerOut(customer_ref=customer.external_ref, name=customer.name)
    except IntegrityError as error:
        raise HTTPException(status_code=409, detail="This name already has an account.") from error


@router.post("/login")
async def sign_in(body: SignIn, session: Session) -> CustomerOut:
    """The same answer for an unknown name and a wrong password."""
    async with session.begin():
        row = (
            await session.execute(
                select(CustomerAccount.password_hash, Customer.external_ref, Customer.name)
                .join(Customer, CustomerAccount.customer_id == Customer.id)
                .where(CustomerAccount.login_name == login_name(body.name))
            )
        ).first()
    stored = row.password_hash if row else NOBODY
    matches = await asyncio.to_thread(password_matches, body.password.get_secret_value(), stored)
    if row is None or not matches:
        raise HTTPException(status_code=401, detail="Wrong name or password.")
    return CustomerOut(customer_ref=row.external_ref, name=row.name)
