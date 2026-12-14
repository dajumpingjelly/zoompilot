# Turbo cooldown (CX-5 2.5T)

## How it works, in plain English

After a drive, when you shift into Park with the engine still running, the driving screen
may say **Turbo cooling, wait 40s, then shut off** and count down. When it reaches zero it
chimes once and says **Safe to shut off**. If there is nothing to wait for (around town),
it shows nothing. Turning the engine off early is not blocked; the screen just goes away.

The car has no turbo temperature sensor that openpilot can read, so the wait is an
**estimate**, not a measurement. While you drive, zoompilot keeps a "how hot is the turbo"
number. It rises when the engine works hard (gas pedal, or the power needed to hold freeway
speed on cruise) and falls when the engine takes it easy, the way metal heats and cools
over about a minute. Hot engine coolant (over 100 C, read from the car) makes the cooling
slower. In Park the countdown is how long idling takes to bring that number down to a
safe level.

Mazda's owner's manual for the 2.5T asks for at least 30 seconds of idle after freeway
driving, a long hill, or towing. Steady 65 mph driving gives about 40 seconds here; 55 mph
about 18; city driving nothing; very hard driving up to 3 minutes.

Settings has a **turbo cooldown** card with an on/off toggle (on by default).

## Which temperatures exist on this car (research, Dec 2026)

| Signal | Where | Can openpilot use it today? |
|---|---|---|
| Engine coolant | CAN 0x420 CHECK_AND_TEMP byte 0, broadcast (opendbc mazda_2017.dbc COOLANT_TEMP) | Yes. Used. raw - 40 = C, inferred: warm public CX-5 logs read 127-135 raw |
| Outdoor air | CAN 0x420 OUTDOOR_TEMP, broadcast | Yes, not used |
| RPM, pedal, speed | CAN 0x202 ENGINE_DATA, broadcast | Yes. Used |
| Engine oil temperature (sensor) | PCM 0x7E0, UDS 0x22 DID 1310 (and others) | No: needs panda firmware |
| Boost air temperature (sensor), boost pressure | PCM 0x7E0, DIDs 0520 / F477 / F470 | No: needs panda firmware |
| Catalytic converter temperature | PCM 0x7E0, DID F43C | No, and it is *estimated* by the PCM, not measured |
| Turbo or exhaust gas temperature | none | Does not exist: the 2.5T PCM has no EGT sensor input |

Sources:
- opendbc dbc/mazda_2017.dbc (CHECK_AND_TEMP, ENGINE_DATA).
- Mazda workshop manual, PCM INSPECTION [SKYACTIV-G 2.5T], 2021 CX-5:
  https://charm.li/Mazda/CX-5%202021%20%28d9p5-1a-22e_ver7%29/esicont/srvc/html/id0140h0802500.html
  (PCM sensor inputs: engine oil temperature, boost air temperature, fuel temperature, exhaust
  gas *pressure*, wastegate position; PID list says "Estimated catalytic converter temperature";
  no exhaust gas temperature sensor).
- OBDb Mazda-CX-5 signal set: https://github.com/OBDb/Mazda-CX-5 (signalsets/v3/default.json).
- Mazdas247 Torque PID list for the 7th-gen turbo:
  https://mazdas247.com/forum/threads/aa-torque-puts-engine-pids-on-the-monitor-free.123882927/
- Mazda owner's manual, Turbocharger Information (SKYACTIV-G 2.5T):
  https://www.mazdausa.com/static/manuals/2024/cx-5/contents/04091000.html
- Garrett says modern cars mostly no longer need cool-down idling:
  https://www.garrettmotion.com/news/newsroom/article/turbocharging-facts-from-garrett-motion/

Reading the PCM (oil and boost air temperature) would make the estimate better, but every
PCM request leaves through the panda, and the Mazda safety mode
(opendbc/safety/modes/mazda.h) only lets the tire reads to 0x720 out. Adding 0x7E0 means new
panda firmware, a reflash, and the same engaged/MADS gating the tire reads have. Not done.

## The model

Code: openpilot/sunnypilot/selfdrive/car/mazda_turbo_cooldown.py, run by card every 10 ms
(TurboCard, called from card_ext). card writes CarStateZP.coolantTemp, turboWaitS and turboSafe;
selfdrived turns them into OnroadEventZP.turboCooling / turboCooled (permanent alerts, so
they show engaged or not).

- load = max(pedal / 4000, 2 x road power / 190 kW). Road power = speed x (mass x accel +
  drag + rolling). The 2x is fitted: at steady 58-74 mph on 137 public MAZDA_CX5_2022
  segments the pedal read a median 0.199 while road power read 0.099.
- heat moves toward load: 60 s lag rising, 60 s lag falling (longer with coolant over 100 C,
  2x at 120 C). Capped at 0.2 while coolant is under 60 C.
- wait = lag x ln(heat / 0.10), capped at 180 s. Shown only in Park, at a standstill, engine
  running, after at least 200 m of driving, and only if it starts at 5 s or more.

## Limits

- An estimate. Lags, the 0.10 "safe" level and the 2x factor are engineering choices, not
  measured turbo temperatures.
- A hill climbed on cruise with the pedal up is under-counted (acceleration does not include
  the slope).
- The coolant offset (raw - 40) is inferred from public logs, not from a Mazda document.
