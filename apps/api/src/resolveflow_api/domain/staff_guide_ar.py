"""The staff guide in Egyptian Arabic, by English sentence. A test keeps it complete."""

ARABIC: dict[str, str] = {
    # what went wrong
    "The customer asked to speak to a person.": "العميل طلب يكلّم موظف.",
    "The delivery records do not match what the customer reported.": (
        "بيانات التوصيل مش متطابقة مع كلام العميل."
    ),
    "The agents' findings contradict each other.": "نتايج الـagents متعارضة مع بعضها.",
    "An agent could not finish, so the review is incomplete.": (
        "فيه agent ما قدرش يكمّل، فالمراجعة ناقصة."
    ),
    "The amount is above what the system may approve alone.": (
        "المبلغ أعلى من اللي النظام يقدر يوافق عليه لوحده."
    ),
    "The complaint came after the time the policy allows.": (
        "الشكوى جت بعد المدة اللي السياسة بتسمح بيها."
    ),
    "Nothing in the records supports or disproves the complaint.": (
        "مفيش حاجة في البيانات تثبت الشكوى أو تنفيها."
    ),
    "The item has to be checked after it comes back.": "المنتج لازم يتفحص بعد ما يرجع.",
    "The customer wants a refund but gave no reason the policy covers.": (
        "العميل عايز فلوسه، بس ما قالش سبب السياسة بتغطيه."
    ),
    "This order already had a refund or a replacement.": (
        "الأوردر ده اتعمله استرجاع أو استبدال قبل كده."
    ),
    "The request needs a goodwill decision that the policy leaves to people.": (
        "الطلب محتاج قرار ودّي، والسياسة سايباه للموظفين."
    ),
    "The delivery is late and the date matters to the customer.": (
        "التوصيل متأخر والميعاد مهم للعميل."
    ),
    "The delivery records are not enough to decide.": "بيانات التوصيل مش كفاية عشان نقرر.",
    "The delivery address is not confirmed.": "عنوان التوصيل مش متأكد.",
    "The system has no rule for this kind of complaint.": (
        "النظام ما عندوش قاعدة للنوع ده من الشكاوى."
    ),
    "The customer agreed to a solution, but carrying it out failed.": (
        "العميل وافق على الحل، بس التنفيذ فشل."
    ),
    "It is not confirmed that this customer owns the order.": (
        "مش متأكدين إن الأوردر ده بتاع العميل ده."
    ),
    "It is not clear which item, or how many, the complaint is about.": (
        "مش واضح الشكوى على أنهي منتج أو كام قطعة."
    ),
    "The customer reports a problem with an item our records do not show as delivered.": (
        "العميل بيشتكي من منتج مش متسجّل عندنا إنه وصل."
    ),
    "The order was paid in a currency the policy does not cover.": (
        "الأوردر مدفوع بعملة السياسة مش بتغطيها."
    ),
    "Too little of the payment is left to refund, because part was already returned.": (
        "الباقي من المدفوع مش كفاية للاسترجاع، لأن جزء منه رجع قبل كده."
    ),
    "The complaint is valid, but neither a replacement nor a refund is possible now.": (
        "الشكوى صحيحة، بس لا الاستبدال ولا الاسترجاع ممكن دلوقتي."
    ),
    "The facts changed after the customer agreed, so the solution was not carried out.": (
        "البيانات اتغيّرت بعد ما العميل وافق، فالحل ما اتنفّذش."
    ),
    "The policy changed after the customer agreed, so nothing was carried out.": (
        "السياسة اتغيّرت بعد ما العميل وافق، فما اتنفّذش حاجة."
    ),
    "The agreed solution does not fit the case records, so nothing was carried out.": (
        "الحل المتفق عليه مش راكب على بيانات الشكوى، فما اتنفّذش حاجة."
    ),
    "The replacement could not be shipped. The stock held for it was released.": (
        "البديل ما اتشحنش، والكمية المحجوزة ليه رجعت للمخزن."
    ),
    "The replacement failed and its stock is still reserved.": (
        "الاستبدال فشل والكمية لسه محجوزة في المخزن."
    ),
    "The system could not settle this complaint on its own.": (
        "النظام ما قدرش يحل الشكوى دي لوحده."
    ),
    # what to do
    "Tell the customer the outcome in plain words, then close the case.": (
        "قول للعميل النتيجة بكلام بسيط، وبعدها اقفل الشكوى."
    ),
    "Read what the customer said and what the assistant had already offered.": (
        "اقرا كلام العميل والحلول اللي المساعد عرضها عليه."
    ),
    "Ask what they were not happy with.": "اسأله إيه اللي ما عجبوش.",
    "Compare the customer's words with the order investigator's findings.": (
        "قارن كلام العميل بنتيجة محقق الأوردرات."
    ),
    "Ask the customer for a photo or the exact details of what arrived.": (
        "اطلب من العميل صورة أو تفاصيل اللي وصله بالظبط."
    ),
    "Ask the carrier or the warehouse which record is right.": (
        "اسأل شركة الشحن أو المخزن أنهي بيان هو الصح."
    ),
    "Read the conflicts listed on the agent cards.": "اقرا التعارضات المكتوبة في كروت الـagents.",
    "Check the disputed fact in the order, stock or payment records.": (
        "راجع النقطة المختلف عليها في بيانات الأوردر أو المخزن أو الدفع."
    ),
    "See which agent failed and what it was meant to check.": (
        "شوف أنهي agent فشل وكان المفروض يراجع إيه."
    ),
    "Check that part yourself in the Inventory or Orders tab.": (
        "راجع الجزء ده بنفسك من المخزن أو الأوردرات."
    ),
    "Check the amount paid and already refunded in the Orders tab.": (
        "راجع المدفوع واللي رجع قبل كده من الأوردرات."
    ),
    "Get a manager's approval for the amount.": "خد موافقة المدير على المبلغ.",
    "Check the delivery date and why the customer is late to report it.": (
        "راجع تاريخ التوصيل وليه العميل اتأخر في الشكوى."
    ),
    "Decide with a manager whether an exception is fair.": (
        "قرر مع المدير إذا كان يستاهل استثناء."
    ),
    "Ask the customer for a photo of the item and the packaging.": (
        "اطلب من العميل صورة للمنتج والتغليف."
    ),
    "Ask the warehouse and the carrier whether anything was reported.": (
        "اسأل المخزن وشركة الشحن لو حد بلّغ عن حاجة."
    ),
    "Arrange the return with the customer.": "اتفق مع العميل على إرجاع المنتج.",
    "Inspect the item on arrival.": "افحص المنتج لما يوصل.",
    "Ask why they want the refund.": "اسأله عايز يرجّع الفلوس ليه.",
    "Check the refund policy for that reason.": "راجع سياسة الاسترجاع للسبب ده.",
    "Check the earlier refund or replacement in the Orders tab.": (
        "راجع الاسترجاع أو الاستبدال القديم من الأوردرات."
    ),
    "Make sure this is a new problem and not the same one again.": (
        "اتأكد إنها مشكلة جديدة مش نفس القديمة."
    ),
    "Review the customer's history and the request.": "راجع تاريخ العميل والطلب.",
    "Agree it with a manager.": "اتفق عليه مع المدير.",
    "Ask the carrier where the parcel is now.": "اسأل شركة الشحن الطرد فين دلوقتي.",
    "Give the customer a realistic date or an alternative.": "ادّي العميل ميعاد واقعي أو بديل.",
    "Ask the carrier for proof of delivery or the last scan.": (
        "اطلب من شركة الشحن إثبات التسليم أو آخر تحديث للطرد."
    ),
    "Confirm the address with the customer.": "أكّد العنوان مع العميل.",
    "Pass it to the carrier.": "ابعته لشركة الشحن.",
    "Read the complaint and ask for any missing detail.": "اقرا الشكوى واسأل عن أي تفصيلة ناقصة.",
    "Decide case by case.": "قرر حسب كل حالة.",
    "See in the timeline which action failed and how many times it was tried.": (
        "شوف في سجل الأحداث أنهي خطوة فشلت واتجرّبت كام مرة."
    ),
    "Check the refund or the stock before doing anything again, to avoid doing it twice.": (
        "راجع الاسترجاع أو المخزن قبل ما تعيد أي حاجة، عشان ما تتعملش مرتين."
    ),
    "Match the caller's name and order number with the Orders tab.": (
        "طابق اسم المتصل ورقم الأوردر من الأوردرات."
    ),
    "Ask the customer which item and how many.": "اسأل العميل أنهي منتج وكام قطعة.",
    "Match it with the order.": "طابقه مع الأوردر.",
    "Check the delivery status in the Orders tab.": "راجع حالة التوصيل من الأوردرات.",
    "Ask the carrier whether the parcel was handed over.": "اسأل شركة الشحن لو الطرد اتسلّم.",
    "Pass the case to finance with the amount and currency.": (
        "حوّل الشكوى للمالية مع المبلغ والعملة."
    ),
    "Compare paid and refunded in the Orders tab.": "قارن المدفوع باللي رجع من الأوردرات.",
    "Ask finance what is owed.": "اسأل المالية العميل ليه كام.",
    "Check the stock in the Inventory tab and when it will be refilled.": (
        "راجع الكمية في المخزن وهتتزوّد إمتى."
    ),
    "Check how much of the payment can still be refunded.": ("راجع كام من المدفوع لسه ممكن يرجع."),
    "Agree an alternative with the customer.": "اتفق مع العميل على بديل.",
    "See in the timeline what changed.": "شوف في سجل الأحداث إيه اللي اتغيّر.",
    "Explain it and agree a new solution.": "اشرحه للعميل واتفقوا على حل جديد.",
    "Check the request against the current policy.": "راجع الطلب على السياسة الحالية.",
    "Compare the agreed offer with the order.": "قارن العرض المتفق عليه بالأوردر.",
    "Agree a correct solution.": "اتفقوا على حل صحيح.",
    "Ask the warehouse why the shipment failed.": "اسأل المخزن الشحنة فشلت ليه.",
    "Check the stock in the Inventory tab before promising another replacement.": (
        "راجع المخزن قبل ما توعد ببديل تاني."
    ),
    "Ask the warehouse to release the reserved stock.": "اطلب من المخزن يفك حجز الكمية.",
    "Read the complaint, the policy decision and the agent findings.": (
        "اقرا الشكوى وقرار السياسة ونتايج الـagents."
    ),
}
