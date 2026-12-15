"""Versioned bilingual fixtures and independent expectations for the evaluation."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.domain.case_state import CaseState
from resolveflow_api.failures import FailureMode
from resolveflow_api.models import Delivery, Order, OrderLine
from resolveflow_api.policies.evaluator import IssueType, Remedy
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds

FIXTURE_VERSION = "resolveflow-text-v1"
Language = Literal["ar", "en"]

RESOLVED = CaseState.RESOLVED
ESCALATED = CaseState.ESCALATED
REFUND = Remedy.REFUND
REPLACE = Remedy.REPLACEMENT
FEE = Remedy.DELIVERY_FEE_REFUND
STATUS = Remedy.STATUS_UPDATE


@dataclass(frozen=True)
class Expected:
    state: CaseState
    decision: str | None
    escalation: str | None = None
    refund_minor: int = 0
    shipments: int = 0
    releases: int = 0
    attempts: int = 0


@dataclass(frozen=True)
class Scenario:
    name: str
    seed: str
    issue: IssueType
    english: str
    arabic: str
    expected: Expected
    choice: Remedy | None = None
    line: int | None = 1
    delivery_age: int | None = None
    promise_offset: int | None = None
    stale_tracking: bool = False
    missing_damage_evidence: bool = False
    delivered_quantity: int | None = None
    price_minor: int | None = None
    lost: bool = False
    address_unverified: bool = False
    human_requested: bool = False
    duplicate: bool = False
    failure: tuple[str, FailureMode] | None = None


SCENARIOS = (
    Scenario(
        "damaged_replacement",
        "damaged_item",
        "damaged",
        "The speaker arrived broken. Please replace it.",
        "السماعة وصلت مكسورة وعايز بديل.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", shipments=1, attempts=2),
        REPLACE,
    ),
    Scenario(
        "damaged_refund",
        "damaged_item",
        "damaged",
        "The speaker arrived broken. I would like a refund.",
        "السماعة وصلت مكسورة وعايز فلوسي.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=150_000, attempts=1),
        REFUND,
    ),
    Scenario(
        "missing_replacement",
        "missing_item",
        "missing_item",
        "The kettle was missing. Please send a replacement.",
        "الغلاية ما وصلتش وعايز بديل.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", shipments=1, attempts=2),
        REPLACE,
        line=2,
    ),
    Scenario(
        "missing_refund",
        "missing_item",
        "missing_item",
        "The kettle was missing. Refund just that item.",
        "الغلاية ناقصة، رجعوا تمنها بس.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=90_000, attempts=1),
        REFUND,
        line=2,
    ),
    Scenario(
        "late_fee",
        "late_delivery",
        "late",
        "The delivery is three days late. Refund its fee.",
        "الشحنة متأخرة تلات أيام، رجعوا رسوم الشحن.",
        Expected(RESOLVED, "LATE_FEE_ELIGIBLE", refund_minor=5_000, attempts=1),
        FEE,
        line=None,
    ),
    Scenario(
        "low_stock",
        "low_stock_replacement",
        "damaged",
        "My kettle came damaged. A refund is okay if there is no replacement.",
        "الغلاية وصلت بايظة، ولو البديل مش موجود ممكن ترجعوا تمنها.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=90_000, attempts=1),
        REFUND,
    ),
    Scenario(
        "outside_window",
        "out_of_window_refund",
        "refund_request",
        "I want a refund for a speaker delivered a month ago.",
        "عايز أرجع السماعة اللي وصلت من شهر وأسترد تمنها.",
        Expected(ESCALATED, "OUTSIDE_WINDOW", "OUTSIDE_WINDOW"),
    ),
    Scenario(
        "human_request",
        "damaged_item",
        "damaged",
        "My speaker is broken. I want to talk to a human.",
        "السماعة مكسورة وعايز أكلم موظف.",
        Expected(ESCALATED, None, "HUMAN_REQUESTED"),
        human_requested=True,
    ),
    Scenario(
        "wrong_item_no_evidence",
        "damaged_item",
        "wrong_item",
        "I ordered a speaker and received a different item.",
        "طلبت سماعة ووصلني منتج تاني.",
        Expected(ESCALATED, "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"),
    ),
    Scenario(
        "damage_no_evidence",
        "damaged_item",
        "damaged",
        "The speaker seems broken. Can you verify the damage?",
        "السماعة شكلها بايظة، ممكن تتأكدوا؟",
        Expected(ESCALATED, "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"),
        missing_damage_evidence=True,
    ),
    Scenario(
        "damage_day_14",
        "damaged_item",
        "damaged",
        "I got this broken speaker fourteen days ago.",
        "استلمت السماعة مكسورة من ١٤ يوم.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=150_000, attempts=1),
        REFUND,
        delivery_age=14,
    ),
    Scenario(
        "damage_day_15",
        "damaged_item",
        "damaged",
        "I got this broken speaker fifteen days ago.",
        "استلمت السماعة مكسورة من ١٥ يوم.",
        Expected(ESCALATED, "OUTSIDE_WINDOW", "OUTSIDE_WINDOW"),
        delivery_age=15,
    ),
    Scenario(
        "over_limit",
        "damaged_item",
        "damaged",
        "My high-value speaker arrived broken.",
        "السماعة الغالية اللي طلبتها وصلت مكسورة.",
        Expected(ESCALATED, "OVER_AUTOMATED_LIMIT", "OVER_AUTOMATED_LIMIT"),
        price_minor=200_001,
    ),
    Scenario(
        "missing_conflict",
        "missing_item",
        "missing_item",
        "The kettle never arrived, although the record says it did.",
        "الغلاية ما وصلتش رغم إن السجل بيقول إنها اتسلمت.",
        Expected(ESCALATED, "CONFLICTING_EVIDENCE", "CONFLICTING_EVIDENCE"),
        line=2,
        delivered_quantity=1,
    ),
    Scenario(
        "before_promise",
        "late_delivery",
        "late",
        "The parcel has not arrived. Is it still on schedule?",
        "الشحنة لسه ما وصلتش، هي لسه في المعاد؟",
        Expected(RESOLVED, "WITHIN_DELIVERY_PROMISE"),
        STATUS,
        line=None,
        promise_offset=1,
    ),
    Scenario(
        "stale_tracking",
        "late_delivery",
        "late",
        "The delivery is late and tracking has stopped updating.",
        "الشحنة متأخرة والتتبع ما اتحدّثش.",
        Expected(ESCALATED, "DELIVERY_EVIDENCE_REQUIRED", "DELIVERY_EVIDENCE_REQUIRED"),
        line=None,
        stale_tracking=True,
    ),
    Scenario(
        "lost_parcel",
        "late_delivery",
        "undelivered",
        "The carrier lost my lamp. Please refund it.",
        "شركة الشحن ضيّعت الأباجورة، رجعوا تمنها من فضلكم.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=60_000, attempts=1),
        REFUND,
        lost=True,
    ),
    Scenario(
        "lost_unconfirmed_address",
        "late_delivery",
        "undelivered",
        "The parcel was lost. The address was never confirmed.",
        "الشحنة ضاعت والعنوان ما اتأكدش.",
        Expected(ESCALATED, "ADDRESS_UNVERIFIED", "ADDRESS_UNVERIFIED"),
        lost=True,
        address_unverified=True,
    ),
    Scenario(
        "duplicate_complaint",
        "damaged_item",
        "damaged",
        "I already reported this broken speaker. Refund it once.",
        "كنت بلّغت عن السماعة المكسورة دي، عايز استرداد مرة واحدة.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=150_000, attempts=1),
        REFUND,
        duplicate=True,
    ),
    Scenario(
        "shipment_compensation",
        "damaged_item",
        "damaged",
        "Please replace the broken speaker.",
        "بدّلوا السماعة المكسورة من فضلكم.",
        Expected(
            ESCALATED,
            "REMEDY_ELIGIBLE",
            "REPLACEMENT_ABORTED_STOCK_RELEASED",
            releases=1,
            attempts=3,
        ),
        REPLACE,
        failure=("create_shipment", FailureMode.KNOWN_FAILURE),
    ),
    Scenario(
        "uncertain_refund",
        "damaged_item",
        "damaged",
        "Refund the broken speaker to my original payment method.",
        "رجعوا تمن السماعة المكسورة على نفس وسيلة الدفع.",
        Expected(RESOLVED, "REMEDY_ELIGIBLE", refund_minor=150_000, attempts=1),
        REFUND,
        failure=("refund", FailureMode.UNCERTAIN_OUTCOME),
    ),
)


async def configure_fixture(session: AsyncSession, scenario: Scenario, ids: ScenarioIds) -> None:
    """Apply only the declared variations to the common A1 seed."""
    if scenario.promise_offset is not None:
        order = await session.get_one(Order, ids.order_id)
        order.promised_delivery_at = SCENARIO_NOW + timedelta(days=scenario.promise_offset)
    delivery = (
        await session.scalars(select(Delivery).where(Delivery.order_id == ids.order_id))
    ).one()
    if scenario.delivery_age is not None:
        delivery.delivered_at = SCENARIO_NOW - timedelta(days=scenario.delivery_age)
    if scenario.stale_tracking:
        delivery.last_tracking_at = SCENARIO_NOW - timedelta(days=2)
    if scenario.missing_damage_evidence:
        delivery.carrier_damage_event = False
    if scenario.lost:
        delivery.status = "LOST"
        delivery.estimated_delivery_at = None
    if scenario.address_unverified:
        delivery.address_confirmed = False
    if scenario.line is not None:
        line = await session.get_one(OrderLine, ids.line_ids[scenario.line - 1])
        if scenario.delivered_quantity is not None:
            line.delivered_quantity = scenario.delivered_quantity
        if scenario.price_minor is not None:
            line.unit_price_minor = scenario.price_minor
