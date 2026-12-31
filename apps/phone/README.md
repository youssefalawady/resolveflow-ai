# Phone calls

Mostafa answers, or makes, ordinary phone calls. Two ways, both using the same API routes as the
web call:

- **A Twilio number**: a real number that works by itself. Twilio has no Egyptian voice numbers.
- **A paired mobile**: an Egyptian number, the SIM in a phone paired with this PC.

# A Twilio number

1. Buy a number with Voice in the Twilio console. Allow Egypt under Voice geographic permissions
   if Mostafa should call Egyptian mobiles.
2. Install [cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/).
3. Set `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` (and `TWILIO_NUMBER` with several numbers),
   start the API with its speech services, then:

       python -m resolveflow_phone.twilio                      # answer calls
       python -m resolveflow_phone.twilio --dial 01XXXXXXXXX   # also call an Egyptian mobile

While the line is open, the help panel in the store also shows "call me": write an Egyptian mobile
and Mostafa rings it. That request uses port 8031, which the tunnel does not reach, and is limited
to one call every 30 seconds.

Each start opens a temporary Cloudflare tunnel and **changes the number's voice webhook** to it.
The tunnel exposes only `/voice` and `/media`, never the API. Requests need Twilio's signature, and
an audio stream must belong to a call Twilio just announced. Cloudflare can take
[2 to 14 minutes](https://github.com/cloudflare/cloudflared/issues/1835) to publish the address, so start
well before a demo and keep it running: a restart waits again. The PC must stay on. A call ends after
15 minutes and two can run at once, because calls cost money. Anyone who has the number can call.

# A paired mobile

The phone carries the call, Windows Phone Link carries its sound, and this program passes it on.
Nothing is opened to the internet.

**Use a spare phone or SIM.** While the program waits with adb, it answers *every* call.

## Set up once

1. Pair the phone in Windows Phone Link and turn on Calls. Make one normal call to check it.
2. Install [VB-CABLE](https://vb-audio.com/Cable/) and restart.
3. Windows Settings > System > Sound: keep your normal speakers as the default **output**, and make
   **CABLE Output** the default **input**. Phone Link has no device setting; it follows these.
   Put the input back to your microphone afterwards.
4. Optional, Android only: install Android platform-tools (`adb`), turn on USB debugging and
   connect the phone by USB. Calls are then answered and dialled for you. Without it, or with an
   iPhone, you press the buttons in Phone Link and Enter here.

## Run

Start the API with its speech services, then:

    python -m resolveflow_phone                        # wait for calls
    python -m resolveflow_phone --dial 01XXXXXXXXX     # call an Egyptian mobile
    python -m resolveflow_phone --by-hand              # press the phone's buttons yourself

`RESOLVEFLOW_API` (default `http://127.0.0.1:8010`) and `PHONE_CABLE` (default `CABLE Input`)
change the API address and the cable's name.

## Limits

- Everything this PC plays is heard as the caller: close other sound, and mute notifications.
- One call at a time. The caller cannot interrupt a reply.
- By hand, the program cannot see a hang-up: it stops after 90 s of silence, or with Ctrl+C.
- The caller is identified by name and order number, as on the web. The number is not checked.
- Call sound is sent to the speech services and not stored.
