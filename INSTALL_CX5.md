# Install this fork on a comma 4

This branch is zoompilot `develop` at `71d74367`, plus three Mazda CX-5 extras, for a comma 4. Tires and light gas are also on their own branches (`cx5-tires`, `cx5-light-gas`) with one pull request each; `cx5` is the combined branch to install.

- **Tires.** Settings shows a **tires** card after the car has been recognized as a Mazda. Open it for the four pressures. Temperatures are on the next card and may stay blank. The comma asks the car only while that page is on screen (and once per drive for leak alerts).
- **Light gas.** While cruise is on, a press of up to a quarter of the pedal held for about 1 second puts `Foot on gas` / `car won't brake` on the driving screen and chimes repeatedly until you let off. Its switch is under Settings > **driving** (docs/zoompilot/mazda-light-gas.md).
- **Turbo cooldown.** Parked after a drive, the driving screen counts down an estimated idle time, then says `Safe to shut off` (docs/zoompilot/mazda-turbo-cooldown.md). Settings shows a **turbo cooldown** card.

Tires are explained in docs/zoompilot/mazda-tires.md.

Neither extra was tried on a car. The tire corner order and the light-pedal cutoff are the ones from the patch notes, not a measurement of this car.

## GitHub name the installer clones

Setup clones `https://github.com/dajumpingjelly/openpilot.git` and checks out `cx5`. The commits are on `dajumpingjelly/zoompilot`. GitHub serves the installer name after this rename, the same way `zoompilot/main` resolves:

1. Open https://github.com/dajumpingjelly/zoompilot/settings
2. Rename the repository to `openpilot` and save.
3. Rename it back to `zoompilot` and save.

https://github.com/dajumpingjelly/openpilot then redirects here. Do that before the comma install below. This branch was pushed without that redirect: the token used here can push branches and cannot rename the repository.

## Install

1. On the comma, open **Settings**, then **software**, and uninstall. The device reboots into setup.
2. Connect Wi-Fi.
3. Choose **Custom Software**.
4. Enter:

```
dajumpingjelly/cx5
```

The full address is `https://installer.comma.ai/dajumpingjelly/cx5`. That clones branch `cx5` through the `dajumpingjelly/openpilot` redirect from the section above.

Leave the device on Wi-Fi until setup finishes. It also clones `opendbc` from `https://github.com/dajumpingjelly/opendbc.git`.

## First boot

This branch has no prebuilt binaries. The first start compiles openpilot on the device. The screen shows a build spinner. That can take a long time. Leave it plugged in.

If the compile runs out of memory, it tries again with fewer jobs, then with one job. If it still fails, the screen says `openpilot failed to build` and openpilot does not start. The car's own systems are unchanged. Fixing a failed build needs the error text from that screen.

After a successful build, the panda is flashed because the tire-read allow-list is in that firmware. Until the flash finishes, pressures stay blank. Steering and cruise from zoompilot still run.

Start the car once so the **tires** and **turbo cooldown** cards and the **light gas alert** switch appear. They stay hidden until the car is recognized as a Mazda.

## Turn the extras off

**Light gas.** Settings, **driving**, then the **light gas alert** switch. It is on until you turn it off.

**Turbo cooldown.** Settings, **turbo cooldown**, then its switch. It is on until you turn it off.

**Tires.** There is no switch that hides the pressure numbers. The comma only asks while the tires page is the page on screen, the car is on, and openpilot is not engaged. Close the page and it stops.

On that same page:

- **leak alerts** is on until you turn it off. On, it reads the four pressures once each drive before openpilot engages, and a parked home-screen note appears if one tire falls behind the other three.
- **steering bus** stays off. Turn it on only if a parked discovery run was silent on the normal bus and answered on the steering bus. It can only be changed while the car is off.
- **swap front to rear** and **metric units** change labels and units. They do not turn the reads on or off.

## Updates

The device follows branch `cx5` on this fork. **Check for update** and **install now** download new commits on `cx5` only.

This branch does not follow `zoompilot/develop` or `zoompilot/main`. When zoompilot publishes newer develop commits, they show up here only after `cx5` is rebased onto that develop and pushed, and the `opendbc` `cx5` branch is moved with it when the submodule base changes. Until that rebase, the device keeps this build.

## Go back to zoompilot

1. Settings, **software**, uninstall.
2. On setup, choose **Custom Software** and enter `zoompilot/main` for the prebuilt release channel, or `zoompilot/develop` for the development line this branch started from.

`zoompilot/main` is already compiled. `zoompilot/develop` may compile on the device the same way this branch does. Coming from this fork, a factory reset (the uninstall path above, or the reset on the software page) drops settings this branch stored.

## What can stop it from starting

- The `cx5` branch is missing on `dajumpingjelly/zoompilot`, or `github.com/dajumpingjelly/openpilot` no longer redirects there. Setup cannot clone, and openpilot never starts.
- The `opendbc` commit recorded in this branch is not on the default branch of `dajumpingjelly/opendbc`. Submodule checkout fails during install.
- Wi-Fi drops during the clone or the first compile.
- The on-device compile fails (the `openpilot failed to build` screen). Retry needs power and the error text. Running out of disk does this too.
- These edits were checked on a desk, not in a car. A compile that succeeds can still be wrong on the road. The panda flash is the extra step the tire reads need; a failed flash does not by itself stop openpilot from opening.
