"""Database schema for ResolveFlow AI (Checkpoint 4, data layer).

Conventions
-----------
* Money is stored as integer minor units (piastres) next to an ISO currency code.
* Timestamps are timezone-aware and stored in UTC.
* "Enum" columns are plain strings guarded by CHECK constraints; the allowed
  values live in the ``*_VALUES`` tuples below so services and seeds share them.
* Invariants are expressed as constraints wherever possible (unique idempotency
  keys, non-negative quantities, ``refunded <= captured``, ``reserved <= on_hand``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# --- allowed values -------------------------------------------------------------------

LANGUAGES = ("ar", "en")
ORDER_STATUSES = ("PLACED", "PACKED", "SHIPPED", "DELIVERED", "CANCELLED")
PAYMENT_STATUSES = ("CAPTURED", "REFUNDED_PARTIAL", "REFUNDED_FULL", "FAILED")
REFUND_STATUSES = ("SUCCEEDED",)
DELIVERY_STATUSES = ("PENDING", "IN_TRANSIT", "DELIVERED", "LOST")
RESERVATION_STATUSES = ("ACTIVE", "RELEASED", "CONSUMED")
SHIPMENT_KINDS = ("ORIGINAL", "REPLACEMENT")
SHIPMENT_STATUSES = ("CREATED", "DISPATCHED", "DELIVERED", "FAILED")
ISSUE_TYPES = (
    "damaged",
    "missing_item",
    "wrong_item",
    "late",
    "undelivered",
    "refund_request",
    "duplicate_charge",
    "other",
)
CASE_STATES = (
    "INTAKE",
    "INVESTIGATE",
    "RECONCILE",
    "PROPOSE",
    "AWAITING_AGREEMENT",
    "EXECUTE",
    "RESOLVED",
    "ESCALATED",
)
ACTION_TYPES = (
    "refund",
    "reserve_stock",
    "release_stock",
    "create_shipment",
    "store_credit",
)
ACTION_STATES = (
    "PLANNED",
    "IN_PROGRESS",
    "SUCCEEDED",
    "FAILED_KNOWN",
    "OUTCOME_UNKNOWN",
    "COMPENSATION_REQUIRED",
    "COMPENSATED",
)
ATTEMPT_STATUSES = ("STARTED", "SUCCEEDED", "FAILED_TRANSIENT", "FAILED_FINAL", "OUTCOME_UNKNOWN")
ACTOR_TYPES = ("customer", "agent", "staff", "system")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# --- foundation -----------------------------------------------------------------------


class ServiceMetadata(Base):
    __tablename__ = "service_metadata"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


# --- business simulation --------------------------------------------------------------


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (CheckConstraint(_in("language", LANGUAGES), name="language_valid"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    external_ref: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False, default="ar")
    phone_masked: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created_at()


class CustomerAccount(Base):
    """A customer's sign-in to the demo store. Only the password's hash is stored."""

    __tablename__ = "customer_accounts"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True
    )
    login_name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    # Asked on a call to know it is the owner; empty until the customer writes it.
    mobile_last4: Mapped[str | None] = mapped_column(String(4))
    # No longer asked for, written or read.
    birth_year: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created_at()


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(_in("status", ORDER_STATUSES), name="status_valid"),
        CheckConstraint("char_length(currency) = 3", name="currency_iso"),
        CheckConstraint("delivery_fee_minor >= 0", name="delivery_fee_non_negative"),
        Index("ix_orders_customer_id", "customer_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EGP")
    delivery_fee_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    promised_delivery_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class OrderLine(Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("order_id", "line_no", name="uq_order_lines_order_id_line_no"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_minor >= 0", name="price_non_negative"),
        CheckConstraint(
            "delivered_quantity >= 0 AND delivered_quantity <= quantity",
            name="delivered_quantity_in_range",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    sku: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    delivered_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(_in("status", PAYMENT_STATUSES), name="status_valid"),
        CheckConstraint("amount_minor > 0", name="amount_positive"),
        CheckConstraint(
            "refunded_minor >= 0 AND refunded_minor <= amount_minor",
            name="refunded_within_captured",
        ),
        CheckConstraint("char_length(currency) = 3", name="currency_iso"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    refunded_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EGP")
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    method_masked: Mapped[str] = mapped_column(String(40), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint(_in("status", REFUND_STATUSES), name="status_valid"),
        CheckConstraint("amount_minor > 0", name="amount_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id"), nullable=False, index=True
    )
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("order_lines.id"))
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="SUCCEEDED")
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint("on_hand >= 0", name="on_hand_non_negative"),
        CheckConstraint("reserved >= 0", name="reserved_non_negative"),
        CheckConstraint("reserved <= on_hand", name="reserved_within_on_hand"),
    )

    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class StockReservation(Base):
    __tablename__ = "stock_reservations"
    __table_args__ = (
        CheckConstraint(_in("status", RESERVATION_STATUSES), name="status_valid"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    sku: Mapped[str] = mapped_column(ForeignKey("inventory_items.sku"), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cases.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Delivery(Base):
    """Carrier/delivery state of an order (one row per order)."""

    __tablename__ = "deliveries"
    __table_args__ = (CheckConstraint(_in("status", DELIVERY_STATUSES), name="status_valid"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    carrier: Mapped[str] = mapped_column(String(60), nullable=False, default="SimCarrier")
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_tracking_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimated_delivery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    carrier_damage_event: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    warehouse_packing_exception: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    address_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str | None] = mapped_column(Text)


class Shipment(Base):
    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint(_in("kind", SHIPMENT_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", SHIPMENT_STATUSES), name="status_valid"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stock_reservations.id"), unique=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    sku: Mapped[str] = mapped_column(String(40), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="CREATED")
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = _created_at()


# --- complaint domain -----------------------------------------------------------------


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (
        CheckConstraint(_in("state", CASE_STATES), name="state_valid"),
        CheckConstraint(_in("language", LANGUAGES), name="language_valid"),
        CheckConstraint("state_version >= 1", name="state_version_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id"), index=True)
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"), index=True)
    related_case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cases.id"))
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="INTAKE")
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    language: Mapped[str] = mapped_column(String(2), nullable=False, default="ar")
    policy_version: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CaseIssue(Base):
    """One complaint issue. ``issue_fingerprint`` is unique: it deduplicates the *same*
    complaint, not every complaint on an order (different issue => different fingerprint)."""

    __tablename__ = "case_issues"
    __table_args__ = (
        CheckConstraint(_in("issue_type", ISSUE_TYPES), name="issue_type_valid"),
        CheckConstraint("quantity IS NULL OR quantity > 0", name="quantity_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("order_lines.id"))
    issue_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity: Mapped[int | None] = mapped_column(Integer)
    issue_fingerprint: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    fingerprint_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class Evidence(Base):
    """Append-oriented evidence. Corrections supersede earlier rows via ``supersedes_id``."""

    __tablename__ = "evidence"
    __table_args__ = (UniqueConstraint("case_id", "content_hash", name="uq_evidence_case_hash"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    source_system: Mapped[str] = mapped_column(String(40), nullable=False)
    source_record_id: Mapped[str | None] = mapped_column(String(80))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = _created_at()
    payload_schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("evidence.id"))


# --- execution ------------------------------------------------------------------------


class Action(Base):
    """A logical business action. ``idempotency_key`` is the final defence against
    duplicate refunds, reservations, or shipments."""

    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint(_in("action_type", ACTION_TYPES), name="action_type_valid"),
        CheckConstraint(_in("state", ACTION_STATES), name="state_valid"),
        CheckConstraint("attempt_count >= 0", name="attempt_count_non_negative"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cases.id"), nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(30), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(30), nullable=False, default="PLANNED")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(80))
    decision_id: Mapped[str | None] = mapped_column(String(80))
    proposal_id: Mapped[str | None] = mapped_column(String(80))
    compensates_action_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("actions.id"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ActionAttempt(Base):
    __tablename__ = "action_attempts"
    __table_args__ = (
        UniqueConstraint("action_id", "attempt_no", name="uq_action_attempts_action_attempt"),
        CheckConstraint(_in("status", ATTEMPT_STATUSES), name="status_valid"),
        CheckConstraint("attempt_no >= 1", name="attempt_no_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    action_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("actions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(80))
    error_detail: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _created_at()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- audit ----------------------------------------------------------------------------


class CaseEvent(Base):
    """Immutable per-case audit trail with a gap-free ``sequence`` per case."""

    __tablename__ = "case_events"
    __table_args__ = (
        UniqueConstraint("case_id", "sequence", name="uq_case_events_case_sequence"),
        CheckConstraint(_in("actor_type", ACTOR_TYPES), name="actor_type_valid"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    actor_type: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(80), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(80))
    causation_id: Mapped[str | None] = mapped_column(String(80))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    occurred_at: Mapped[datetime] = _created_at()


class Conversation(Base):
    """Private, bounded working memory. The case ledger remains independent."""

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    scope: Mapped[str] = mapped_column(String(50))
    pending_review: Mapped[uuid.UUID | None] = mapped_column(UUID)
    revision: Mapped[int] = mapped_column(Integer)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    messages: Mapped[list[str]] = mapped_column(JSON)
    reply: Mapped[dict[str, Any]] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))


class CustomerSession(Base):
    __tablename__ = "customer_sessions"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customer_accounts.customer_id", ondelete="CASCADE")
    )
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
