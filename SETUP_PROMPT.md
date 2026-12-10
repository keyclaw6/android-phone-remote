# Setup prompt

Give everything below the line to a coding agent (Codex, Claude Code or similar) on the computer
that the phone or phones are plugged into by USB, with USB debugging turned on.

---

Set up remote control of the Android phone(s) plugged into this computer, so that you and any later
Codex session on this computer, including one he reaches through ChatGPT on his phone, can read and
operate each phone from anywhere, over USB or over Tailscale, with
https://github.com/keyclaw6/android-phone-remote. Read its README first. In every command for one
phone, name it with `-p NAME`, so that with several phones you never act on the wrong one. Do every
step yourself, including steps on the phone: you can drive the phone's screen with `phone u2` once
step 2 works.
Ask the phone's owner only for what needs him: tapping "Allow USB debugging", his PIN or unlock,
signing in to his Tailscale account, and a yes before you reboot a phone or uninstall anything.

Done means all of this holds, and you have checked each item yourself:

1. `phone list` shows every connected phone under a name he recognizes, with its USB serial and
   Tailscale address.
2. With the USB cable unplugged, `phone -p NAME status`, `phone -p NAME u2 observe` and
   `phone -p NAME u2 stop` work over the network, on Wi-Fi and with Wi-Fi off (mobile data).
3. After a reboot on Wi-Fi and his unlock, the network route comes back by itself, without USB and
   without anyone opening an app.
4. From ChatGPT on his phone (the Codex remote connection to this computer, see step 6), a new
   chat that asks to use the `android-phone` skill to say what is on that phone's screen gets the
   right answer, and the u2 session is stopped afterwards.

## Steps

1. **This computer.** It needs `git`, `adb` (Android platform-tools), `uv` and Tailscale. Install
   what is missing with the system's package manager (`brew` on macOS, `winget` on Windows). Clone
   the repository to `~/android-phone-remote` and put `phone` on PATH: on macOS and Linux
   `ln -s ~/android-phone-remote/phone ~/.local/bin/phone` (any PATH folder); on Windows add the
   repository folder to the user PATH, where `phone.cmd` runs it. (Windows support is written but
   was not tested before release: if something fails there, fix it.) Install the skill for
   every agent harness on this computer by linking `~/android-phone-remote/skills/android-phone`
   (or copy it, where links are not possible) into each skills folder that exists or the harness reads: `~/.agents/skills/` and
   `~/.codex/skills/` for Codex, `~/.claude/skills/` for Claude Code.
2. **Each phone over USB.** `adb devices -l` must show it as `device`; if it shows `unauthorized`,
   he taps "Allow" with "Always allow from this computer" ticked. Ask him what to call each phone,
   then `phone add NAME --serial SERIAL --model MODEL`. Check `phone -p NAME --route usb status`
   and `phone -p NAME --route usb u2 observe`, then `phone -p NAME u2 stop`.
3. **Tailscale.** It is what lets this computer reach the phone away from home (on mobile data
   the phone sits behind the carrier's network and cannot be reached directly). He needs no new
   password: a Tailscale account is made by signing in with his existing Google account, on the
   free Personal plan. Explain that to him and do it with his yes. Install Tailscale on this
   computer and sign in (`tailscale up`, or the app on macOS/Windows; choose "Sign in with Google"
   and his Google account in the browser). On each phone install Tailscale from Google Play
   (`phone -p NAME adb shell am start -a android.intent.action.VIEW -d
   market://details?id=com.tailscale.ipn`) and sign in with the same Google account, which is
   usually already on the phone. Allow the VPN prompt. Make it survive reboots: in Android settings
   set Tailscale as Always-on VPN, and set its battery use to Unrestricted (Samsung: also add it to
   "Never sleeping apps"). Find the phone's 100.x address with `tailscale status` on this computer
   and save it: `phone add NAME --address 100.x.y.z:5555`.
   If he does not want Tailscale, use the home network instead: give the phone a fixed address in
   the router (DHCP reservation) or read it with `phone -p NAME adb shell ip -4 addr show wlan0`,
   and save `phone add NAME --address 192.168.x.y:5555`. Then control works only while the phone
   is on the same Wi-Fi as this computer: tell him so, and skip the mobile-data check in step 5.
4. **Keep network ADB open (port 5555) across reboots.** Android closes it on every reboot. Install
   Shizuku-Next, an open-source app that starts itself at boot through wireless debugging and, in
   TCP mode, reopens port 5555: download the newest release APK from
   https://github.com/rushiranpise/Shizuku-Next/releases and `phone -p NAME adb install -r FILE`.
   If the original Shizuku (same package, other signing key) is installed, other apps may depend
   on it: ask him before uninstalling it. Open Shizuku-Next, start it through wireless debugging
   (Android 11 or newer, phone on Wi-Fi; the app walks through pairing, and the pairing code may
   need his help), then in its settings turn on Start on boot, Watchdog and TCP mode (port 5555),
   and set its battery use to Unrestricted. The labels may differ by version: read the screen. Its
   start after a reboot needs Wi-Fi; if the app offers starting without Wi-Fi, turn that on too, but
   do not promise it. Check `phone -p NAME --route net status`. On Android 10 or older there is no
   wireless debugging: use `phone -p NAME tcpip` over USB after each reboot, and tell him that limit.
5. **Prove it.** Unplug USB, check item 2 above on Wi-Fi and on mobile data, then turn Wi-Fi back
   on. With his yes, reboot the phone (`phone -p NAME adb reboot`, never during a call), let him
   unlock it, wait two minutes, and check item 3. If 5555 does not come back, read Shizuku-Next's
   start log on the phone and fix the cause (Wi-Fi at boot, battery restriction, pairing lost)
   before you call it done. Tell him the one limit: after a reboot away from Wi-Fi, remote control
   may only return once the phone is on Wi-Fi again.
6. **ChatGPT on his phone can use it.** Control from the ChatGPT app goes through OpenAI's Codex
   remote connections (https://developers.openai.com/codex/remote-connections): the host must run
   the ChatGPT desktop app on macOS or Windows, signed in to his account; setup starts in that app
   (Settings > Connections, then he scans a QR code with ChatGPT on his phone) and cannot be done
   from the Codex CLI. On Linux there is no such host app: tell him, and use the Codex CLI there
   instead. Keep the computer awake and plugged in, as that page says. Codex's sandbox can block
   the network, the adb server and writes outside the workspace that `phone` needs (`~/.cache/uv`,
   `~/.cache/phone-remote`, `~/.android`, the temp folder): if the test below fails for that
   reason, change his Codex settings just enough (for example `network_access` and
   `writable_roots` under `[sandbox_workspace_write]` in `~/.codex/config.toml`), then test again.
   The test is item 4 above, run from his phone, by him or by you through the phone's own screen.

Report back to him in plain words: which phones are set up, what you tested and how it went, and
anything that still needs him. Keep any PIN or pairing code out of files, logs and your report.
