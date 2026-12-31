"""Store accounts of the demo shop: a name and a password, so each customer sees only their orders.

Development and test only, like the rest of the demo shop. Signing in issues an HttpOnly cookie.
The customer reference identifies the selected account, but does not authenticate it.
There is no password reset and no limit on tries, so this is not sign-in for a public site.
"""

import asyncio
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.config import get_settings
from resolveflow_api.domain.passwords import NOBODY, hash_password, password_matches
from resolveflow_api.models import Customer, CustomerAccount, CustomerSession
from resolveflow_api.routes.complaints import Clock, complaint_session
from resolveflow_api.routes.demo import CustomerOut

router = APIRouter(prefix="/demo", tags=["demo"])
Session = Annotated[AsyncSession, Depends(complaint_session)]
AccountName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


MobileText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AccountName
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class SignUp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AccountName
    password: Annotated[SecretStr, Field(min_length=6, max_length=128)]
    # Mostafa asks for its last digits on a call, to know it is the owner.
    mobile: MobileText
    language: Literal["ar", "en"] = "ar"
    # A customer made in this browser before accounts had passwords, to keep their orders.
    claim: Annotated[str, StringConstraints(min_length=1, max_length=40)] | None = None


class OwnerDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile: MobileText


class OwnerDetailsSaved(BaseModel):
    saved: bool


SignedIn = Annotated[str, Header(alias="X-Demo-Customer-Ref", min_length=1, max_length=40)]


def last_four(mobile: str) -> str:
    """The end of an Egyptian mobile number: all that is kept of it."""
    digits = re.sub(r"\D", "", mobile)
    if not re.fullmatch(r"(?:0|20|0020)?1[0125]\d{8}", digits, re.ASCII):
        raise HTTPException(status_code=422, detail="Not an Egyptian mobile number.")
    return digits[-4:]


async def account_of(session: AsyncSession, customer_ref: str) -> CustomerAccount:
    account = await session.scalar(
        select(CustomerAccount)
        .join(Customer, CustomerAccount.customer_id == Customer.id)
        .where(Customer.external_ref == customer_ref)
    )
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return account


COOKIE = "resolveflow_session"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue(
    session: AsyncSession, customer_id: UUID, response: Response, request: Request
) -> None:
    token = secrets.token_urlsafe(32)
    previous = request.cookies.get(COOKIE)
    if previous:
        await session.execute(
            delete(CustomerSession).where(CustomerSession.digest == digest(previous))
        )
    session.add(
        CustomerSession(
            digest=digest(token),
            customer_id=customer_id,
            expires=datetime.now(UTC) + timedelta(hours=24),
        )
    )
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="strict",
        max_age=86400,
        secure=request.url.scheme == "https",
    )


async def authorize(request: Request, session: Session) -> None:
    """Only legacy fictional customers without an account use the demo header alone."""
    if len(request.headers.getlist("X-Demo-Customer-Ref")) > 1:
        raise HTTPException(400, "Ambiguous customer.")
    ref = request.headers.get("X-Demo-Customer-Ref")
    settings = get_settings()
    if settings.app_env not in {"development", "test"}:
        raise HTTPException(404, "Not found.")
    demo = settings.allow_unsigned_demo and request.url.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
        "api",
        "test",
        "testserver",
    }
    if request.url.path.startswith("/calls/"):
        # Nobody signs in on a phone. The owner questions decide who the caller is, and an account
        # sent with a call only narrows it down to that account's own orders.
        return
    if not ref:
        if not demo and request.url.path.startswith(("/complaints/conversation", "/desk")):
            raise HTTPException(401, "Sign in again.")
        return
    if demo and not ref.startswith("WEB-"):
        return
    async with session.begin():
        account = await session.scalar(
            select(CustomerAccount.customer_id).join(Customer).where(Customer.external_ref == ref)
        )
        if account is None and demo:
            return
        if account is None:
            raise HTTPException(401, "Sign in again.")
        token = request.cookies.get(COOKIE, "")
        login = await session.get(CustomerSession, digest(token)) if token else None
        if not login or login.customer_id != account or login.expires <= datetime.now(UTC):
            raise HTTPException(401, "Sign in again.")


@router.get("/owner-details", dependencies=[Depends(authorize)])
async def owner_details(session: Session, customer_ref: SignedIn) -> OwnerDetailsSaved:
    """Whether the account has them. The details themselves are never sent back."""
    async with session.begin():
        account = await account_of(session, customer_ref)
        return OwnerDetailsSaved(saved=account.mobile_last4 is not None)


@router.put("/owner-details", dependencies=[Depends(authorize)])
async def save_owner_details(
    body: OwnerDetails, session: Session, customer_ref: SignedIn
) -> OwnerDetailsSaved:
    """What Mostafa asks on a call. Only the last four digits of the mobile are kept."""
    ending = last_four(body.mobile)
    async with session.begin():
        account = await account_of(session, customer_ref)
        account.mobile_last4 = ending
    return OwnerDetailsSaved(saved=True)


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


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, session: Session) -> None:
    async with session.begin():
        await session.execute(
            delete(CustomerSession).where(
                CustomerSession.digest == digest(request.cookies.get(COOKIE, ""))
            )
        )
    response.delete_cookie(COOKIE)


@router.post("/accounts", status_code=201)
async def sign_up(
    body: SignUp, response: Response, request: Request, session: Session, now: Clock
) -> CustomerOut:
    login = login_name(body.name)
    ending = last_four(body.mobile)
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
                    mobile_last4=ending,
                    created_at=now,
                )
            )
            await session.flush()
            await issue(session, customer.id, response, request)
            return CustomerOut(customer_ref=customer.external_ref, name=customer.name)
    except IntegrityError as error:
        raise HTTPException(status_code=409, detail="This name already has an account.") from error


@router.post("/login")
async def sign_in(
    body: SignIn, response: Response, request: Request, session: Session
) -> CustomerOut:
    """The same answer for an unknown name and a wrong password."""
    async with session.begin():
        row = (
            await session.execute(
                select(
                    CustomerAccount.password_hash, Customer.external_ref, Customer.name, Customer.id
                )
                .join(Customer, CustomerAccount.customer_id == Customer.id)
                .where(CustomerAccount.login_name == login_name(body.name))
            )
        ).first()
    stored = row.password_hash if row else NOBODY
    matches = await asyncio.to_thread(password_matches, body.password.get_secret_value(), stored)
    if row is None or not matches:
        raise HTTPException(status_code=401, detail="Wrong name or password.")
    async with session.begin():
        await issue(session, row.id, response, request)
    return CustomerOut(customer_ref=row.external_ref, name=row.name)
