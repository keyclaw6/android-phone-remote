# android-phone-remote

Let an AI agent (Codex, Claude Code and others) on your computer read and operate your own Android
phone, over USB at the desk or from anywhere over Tailscale. Built for talking to the agent from the
phone itself, by voice (for example ChatGPT's Codex remote connection to your computer), and having
it do the steps on the phone for you.

To set it up, give [SETUP_PROMPT.md](SETUP_PROMPT.md) to an agent on the computer the phone is
plugged into.

## How it works

```
agent on your computer ──► phone (this repo) ──► adb ──USB, or Tailscale to port 5555──► adbd on the phone
                                                  └─► uiautomator2 server on the phone (port 9008, only while in use)
```

- **`phone`** picks the route (USB first, then the phone's Tailscale address), and runs adb or the
  screen driver against it. Phones are named in `~/.config/phone-remote/phones.toml`.
- **`u2ctl.py`** drives the screen through [uiautomator2](https://github.com/openatx/uiautomator2).
  Every action prints the new screen as one line per element with a ref (`e7 Button 'Send'
  [x1,y1,x2,y2]`) that the next call can tap. It reads the screen in about 0.4 s over USB and 0.8 s
  over Tailscale. It types through the field's own set-text action, so it never installs a keyboard,
  touches the clipboard or changes a setting. The only thing it puts on the phone is uiautomator2's
  server file in `/data/local/tmp`, which runs only while a small keeper process on the computer
  holds it: it stops after 2 idle minutes or on `phone u2 stop`.
- **Tailscale** on the phone and the computer connects them from anywhere, on Wi-Fi or mobile data.
- **[Shizuku-Next](https://github.com/rushiranpise/Shizuku-Next)** on the phone, with Start on boot
  and TCP mode, reopens network ADB on port 5555 after a reboot, once the phone is on Wi-Fi.
  Without it, Android closes the port on each reboot and you must reopen it over USB (`phone tcpip`).
- **`skills/android-phone/SKILL.md`** tells the agent how to use all this, and that it asks you
  before anything that sends, pays, posts or deletes.

## Use

```sh
phone status                    # route, model, battery, screen, locked
phone u2 observe                # what is on the screen
phone u2 tap --text 'Settings'
phone u2 type 'hello' --ref e5
phone u2 screenshot
phone u2 stop                   # always when done
phone adb shell dumpsys battery
phone sms Google                # newest SMS from a sender, for sign-in codes
```

`phone --help` and `phone u2 --help` list everything. `-p NAME` picks a phone when there are
several; `--route usb|net` forces a route.

Requirements: macOS, Linux or Windows (`phone.cmd` runs it there; Windows is not yet tested), `adb`,
`uv` (it installs the pinned Python packages on first run), Tailscale, and an Android phone with USB
debugging; Android 11 or newer for the automatic reopening after reboot.

## What is open on the phone

- **Port 5555 (ADB)** listens on every network the phone is on. Only computers whose ADB key the
  phone owner approved ("Allow USB debugging") can use it.
- **Port 9008 (uiautomator2)** accepts connections without a password while a `phone u2` session
  runs. Keep sessions short and end them with `phone u2 stop`.
- While the uiautomator2 server runs, Android pauses the phone's accessibility services (some
  launchers, voice keyboards, screen readers); they come back when it stops.

## License

MIT
