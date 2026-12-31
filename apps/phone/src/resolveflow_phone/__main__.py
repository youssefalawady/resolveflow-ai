"""python -m resolveflow_phone            answer calls to the paired phone
python -m resolveflow_phone --dial NUM     call an Egyptian mobile"""

import argparse
import logging
import os
import time

from resolveflow_phone.api import Api
from resolveflow_phone.call import PhoneCall
from resolveflow_phone.mobile import (
    IDLE,
    IN_CALL,
    RINGING,
    Adb,
    Buttons,
    ByHand,
    MobileLine,
    egyptian_mobile,
)


def wait_for(buttons: Buttons, wanted: int, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if buttons.state() == wanted:
            return True
        time.sleep(0.5)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="resolveflow_phone", description=__doc__)
    parser.add_argument("--dial", metavar="NUMBER", help="call this Egyptian mobile")
    parser.add_argument("--language", choices=["ar", "en"], default="ar")
    parser.add_argument("--by-hand", action="store_true", help="press the phone's buttons yourself")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    try:
        number = egyptian_mobile(args.dial) if args.dial else None
    except ValueError as error:
        parser.error(str(error))

    adb = Adb.found()
    if not adb and not args.by_hand:
        print("adb was not found: you will press the phone's buttons yourself.")
    buttons: Buttons = ByHand() if args.by_hand or not adb else Adb(adb)
    line = MobileLine(buttons, os.environ.get("PHONE_CABLE", "CABLE Input"))
    api = Api(os.environ.get("RESOLVEFLOW_API", "http://127.0.0.1:8010"))

    def talk() -> None:
        try:
            PhoneCall(line, api, args.language).run()
        finally:
            if buttons.state() != IDLE:
                buttons.hang_up()
        print("Call ended.")

    if number:
        buttons.dial(number)
        # Android says "in call" as soon as it dials, so someone has to say when they answered.
        if isinstance(buttons, Adb):
            input("Press Enter when they answer... ")
        if buttons.state() == IN_CALL:
            talk()
        return
    print("Waiting for calls. Ctrl+C stops.")
    while True:
        if isinstance(buttons, Adb):
            if buttons.state() != RINGING:
                time.sleep(0.5)
                continue
            buttons.answer()
            if not wait_for(buttons, IN_CALL, 5):
                continue
        else:
            buttons.answer()
        talk()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
