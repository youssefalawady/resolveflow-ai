"""What an escalation reason means for the person who takes the case, and how to work it.

Fixed text, not model output: the steps staff follow must not change from one case to the next.
The guide is advice. It grants nothing and moves no money or stock.
"""

from pydantic import BaseModel, computed_field

from resolveflow_api.domain.staff_guide_ar import ARABIC


class Guide(BaseModel):
    problem: str
    steps: list[str]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def problem_ar(self) -> str:
        return ARABIC[self.problem]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def steps_ar(self) -> list[str]:
        return [ARABIC[step] for step in self.steps]


TELL = "Tell the customer the outcome in plain words, then close the case."

GUIDES: dict[str, Guide] = {
    "HUMAN_REQUESTED": Guide(
        problem="The customer asked to speak to a person.",
        steps=[
            "Read what the customer said and what the assistant had already offered.",
            "Ask what they were not happy with.",
            TELL,
        ],
    ),
    "CONFLICTING_EVIDENCE": Guide(
        problem="The delivery records do not match what the customer reported.",
        steps=[
            "Compare the customer's words with the order investigator's findings.",
            "Ask the customer for a photo or the exact details of what arrived.",
            "Ask the carrier or the warehouse which record is right.",
            TELL,
        ],
    ),
    "AGENT_CONFLICT": Guide(
        problem="The agents' findings contradict each other.",
        steps=[
            "Read the conflicts listed on the agent cards.",
            "Check the disputed fact in the order, stock or payment records.",
            TELL,
        ],
    ),
    "AGENT_FAILURE": Guide(
        problem="An agent could not finish, so the review is incomplete.",
        steps=[
            "See which agent failed and what it was meant to check.",
            "Check that part yourself in the Inventory or Orders tab.",
            TELL,
        ],
    ),
    "OVER_AUTOMATED_LIMIT": Guide(
        problem="The amount is above what the system may approve alone.",
        steps=[
            "Check the amount paid and already refunded in the Orders tab.",
            "Get a manager's approval for the amount.",
            TELL,
        ],
    ),
    "OUTSIDE_WINDOW": Guide(
        problem="The complaint came after the time the policy allows.",
        steps=[
            "Check the delivery date and why the customer is late to report it.",
            "Decide with a manager whether an exception is fair.",
            TELL,
        ],
    ),
    "INSUFFICIENT_EVIDENCE": Guide(
        problem="Nothing in the records supports or disproves the complaint.",
        steps=[
            "Ask the customer for a photo of the item and the packaging.",
            "Ask the warehouse and the carrier whether anything was reported.",
            TELL,
        ],
    ),
    "RETURN_REVIEW_REQUIRED": Guide(
        problem="The item has to be checked after it comes back.",
        steps=["Arrange the return with the customer.", "Inspect the item on arrival.", TELL],
    ),
    "REFUND_BASIS_REQUIRES_REVIEW": Guide(
        problem="The customer wants a refund but gave no reason the policy covers.",
        steps=["Ask why they want the refund.", "Check the refund policy for that reason.", TELL],
    ),
    "PRIOR_REMEDY_REVIEW": Guide(
        problem="This order already had a refund or a replacement.",
        steps=[
            "Check the earlier refund or replacement in the Orders tab.",
            "Make sure this is a new problem and not the same one again.",
            TELL,
        ],
    ),
    "GOODWILL_REVIEW_REQUIRED": Guide(
        problem="The request needs a goodwill decision that the policy leaves to people.",
        steps=["Review the customer's history and the request.", "Agree it with a manager.", TELL],
    ),
    "TIME_CRITICAL_DELIVERY": Guide(
        problem="The delivery is late and the date matters to the customer.",
        steps=[
            "Ask the carrier where the parcel is now.",
            "Give the customer a realistic date or an alternative.",
            TELL,
        ],
    ),
    "DELIVERY_EVIDENCE_REQUIRED": Guide(
        problem="The delivery records are not enough to decide.",
        steps=["Ask the carrier for proof of delivery or the last scan.", TELL],
    ),
    "ADDRESS_UNVERIFIED": Guide(
        problem="The delivery address is not confirmed.",
        steps=["Confirm the address with the customer.", "Pass it to the carrier.", TELL],
    ),
    "UNSUPPORTED_ISSUE": Guide(
        problem="The system has no rule for this kind of complaint.",
        steps=["Read the complaint and ask for any missing detail.", "Decide case by case.", TELL],
    ),
    "REMEDY_EXECUTION_FAILED": Guide(
        problem="The customer agreed to a solution, but carrying it out failed.",
        steps=[
            "See in the timeline which action failed and how many times it was tried.",
            "Check the refund or the stock before doing anything again, to avoid doing it twice.",
            TELL,
        ],
    ),
    "OWNERSHIP_UNVERIFIED": Guide(
        problem="It is not confirmed that this customer owns the order.",
        steps=["Match the caller's name and order number with the Orders tab.", TELL],
    ),
    "AFFECTED_SUBJECT_UNVERIFIED": Guide(
        problem="It is not clear which item, or how many, the complaint is about.",
        steps=["Ask the customer which item and how many.", "Match it with the order.", TELL],
    ),
    "DELIVERY_NOT_CONFIRMED": Guide(
        problem="The customer reports a problem with an item our records do not show as delivered.",
        steps=[
            "Check the delivery status in the Orders tab.",
            "Ask the carrier whether the parcel was handed over.",
            TELL,
        ],
    ),
    "UNSUPPORTED_CURRENCY": Guide(
        problem="The order was paid in a currency the policy does not cover.",
        steps=["Pass the case to finance with the amount and currency.", TELL],
    ),
    "INSUFFICIENT_UNREFUNDED_AMOUNT": Guide(
        problem="Too little of the payment is left to refund, because part was already returned.",
        steps=["Compare paid and refunded in the Orders tab.", "Ask finance what is owed.", TELL],
    ),
    "NO_AUTOMATED_REMEDY": Guide(
        problem="The complaint is valid, but neither a replacement nor a refund is possible now.",
        steps=[
            "Check the stock in the Inventory tab and when it will be refilled.",
            "Check how much of the payment can still be refunded.",
            "Agree an alternative with the customer.",
            TELL,
        ],
    ),
    "PROPOSAL_CHANGED": Guide(
        problem="The facts changed after the customer agreed, so the solution was not carried out.",
        steps=["See in the timeline what changed.", "Explain it and agree a new solution.", TELL],
    ),
    "AUTHORIZATION_CHANGED": Guide(
        problem="The policy changed after the customer agreed, so nothing was carried out.",
        steps=["Check the request against the current policy.", TELL],
    ),
    "INVALID_AGREED_REMEDY": Guide(
        problem="The agreed solution does not fit the case records, so nothing was carried out.",
        steps=["Compare the agreed offer with the order.", "Agree a correct solution.", TELL],
    ),
    "REPLACEMENT_ABORTED_STOCK_RELEASED": Guide(
        problem="The replacement could not be shipped. The stock held for it was released.",
        steps=[
            "Ask the warehouse why the shipment failed.",
            "Check the stock in the Inventory tab before promising another replacement.",
            TELL,
        ],
    ),
    "STOCK_RELEASE_FAILED": Guide(
        problem="The replacement failed and its stock is still reserved.",
        steps=["Ask the warehouse to release the reserved stock.", TELL],
    ),
}

DEFAULT = Guide(
    problem="The system could not settle this complaint on its own.",
    steps=["Read the complaint, the policy decision and the agent findings.", TELL],
)


def guide_for(reason: str | None) -> Guide:
    return GUIDES.get(reason or "", DEFAULT)
