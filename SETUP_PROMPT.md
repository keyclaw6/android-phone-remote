# Setup prompt

Paste everything below the line into a coding agent (Codex, Claude Code or similar) on the computer
that the phone or phones are plugged into by USB, with USB debugging turned on. It is written for
someone used to working with agents who sits with the phone's owner and does the hands-on steps.

---

Set up remote control of the Android phone(s) plugged into this computer with
https://github.com/keyclaw6/android-phone-remote (read its README first). Goal: you and any later
Codex session on this computer, including one reached through ChatGPT on the phone, can read and
operate each phone from anywhere, over USB or over Tailscale.

**Who is here.** I am setting this up with the phones' owner, my dad. I am used to working with
agents: be brief and technical, no hand-holding. Do every step yourself, including steps on the
phone (drive its screen with `phone u2` once step 2 works). Hand me only what needs a person: a tap
on an on-phone system prompt you cannot reach (USB debugging, VPN permission), his PIN or unlock,
his Google sign-in, a pairing code, a yes before you reboot a phone or uninstall anything. Batch
those requests where you can, each as one line of exactly what to do. I have authority to say yes
for him. Tailscale is decided; do not offer alternatives.

**Rules.** In every command for one phone, name it with `-p NAME`, so that with several phones you
never act on the wrong one. Keep any PIN or pairing code out of files, logs and your messages. If a
step blocks you, find another way, and tell me what you changed; stop after two failed approaches
on one problem and tell me what you tried.

**Done** means all of this holds, each item checked by you:

1. `phone list` shows every phone under the name I give it, with its USB serial and Tailscale address.
2. With USB unplugged, `phone -p NAME status`, `phone -p NAME u2 observe` and `phone -p NAME u2
   stop` work over the network, on Wi-Fi and with Wi-Fi off (mobile data).
3. After a reboot on Wi-Fi and an unlock, the network route comes back by itself, without USB and
   without anyone opening an app.
4. From ChatGPT on his phone (Codex remote connection to this computer, step 6), a new chat that
   asks to use the `android-phone` skill to say what is on that phone's screen gets it right, and
   the u2 session is stopped afterwards.

## Steps

1. **This computer.** Needs `git`, `adb` (platform-tools), `uv` and Tailscale; install what is
   missing (`brew` on macOS, `winget` on Windows). Clone the repo to `~/android-phone-remote` and
   put `phone` on PATH: macOS/Linux `ln -s ~/android-phone-remote/phone ~/.local/bin/phone`;
   Windows: add the repo folder to the user PATH (`phone.cmd`). Windows support is untested: fix
   what breaks. Link (or copy) `skills/android-phone` into every skills folder a harness here
   reads: `~/.agents/skills/` and `~/.codex/skills/` for Codex, `~/.claude/skills/` for Claude Code.
2. **Each phone over USB.** `adb devices -l` must show `device` (if `unauthorized`, ask me to tap
   "Allow" with "Always allow" ticked). Ask me for a name per phone, then
   `phone add NAME --serial SERIAL --model MODEL`; check `phone -p NAME --route usb status` and
   `phone -p NAME --route usb u2 observe`, then `phone -p NAME u2 stop`.
3. **Tailscale**, on his Google account (free Personal plan; "Sign in with Google" creates the
   account, no new password). This computer: install and sign in (`tailscale up` or the app). Each
   phone: install from Google Play (`phone -p NAME adb shell am start -a
   android.intent.action.VIEW -d market://details?id=com.tailscale.ipn`), sign in with the same
   Google account, accept the VPN prompt. Make it survive reboots: Always-on VPN for Tailscale in
   Android settings, battery Unrestricted (Samsung: also "Never sleeping apps"). Get the phone's
   100.x address from `tailscale status` and `phone add NAME --address 100.x.y.z:5555`.
4. **Keep network ADB (port 5555) open across reboots.** Android closes it on every reboot.
   Install the newest release APK of Shizuku-Next
   (https://github.com/rushiranpise/Shizuku-Next/releases) with `phone -p NAME adb install -r FILE`;
   it starts itself at boot through wireless debugging and in TCP mode reopens 5555. If the
   original Shizuku is installed (same package, other key), other apps may use it: ask me before
   uninstalling. Start Shizuku-Next through wireless debugging (Android 11+, phone on Wi-Fi; pairing
   may need me for the code), then turn on Start on boot, Watchdog and TCP mode (port 5555), and set
   its battery use to Unrestricted; labels vary by version, read the screen. Its start after a
   reboot needs Wi-Fi; turn on starting without Wi-Fi if offered, but do not count on it. Check
   `phone -p NAME --route net status`. Android 10 or older has no wireless debugging: then
   `phone -p NAME tcpip` over USB after each reboot, and tell me.
5. **Prove it.** Unplug USB, check done item 2 on Wi-Fi and on mobile data, then Wi-Fi back on.
   With my yes, reboot (`phone -p NAME adb reboot`, never during a call), have it unlocked, wait two
   minutes, check done item 3. If 5555 does not come back, read Shizuku-Next's start log and fix
   the cause (Wi-Fi at boot, battery restriction, pairing lost).
6. **ChatGPT on his phone.** It goes through OpenAI's Codex remote connections
   (https://developers.openai.com/codex/remote-connections): the host runs the ChatGPT desktop app
   on macOS or Windows, signed in to his account; setup starts there (Settings > Connections, QR
   code scanned with ChatGPT on his phone), not from the Codex CLI. Linux has no host app: tell me
   and stop at the CLI. Keep the computer awake and plugged in. Codex's sandbox can block the
   network, the adb server and writes `phone` needs (`~/.cache/uv`, `~/.cache/phone-remote`,
   `~/.android`, the temp folder); if done item 4 fails for that, change his Codex settings just
   enough (e.g. `network_access` and `writable_roots` under `[sandbox_workspace_write]` in
   `~/.codex/config.toml`) and test again. Run done item 4 through the phone's screen yourself or
   have me do it.

**Report** to me: per phone, each done item with pass/fail and the evidence; what you changed
beyond these steps; what is untested or still needs a person. Then a two-line summary I can read to
my dad: what he can now do, and the one limit (after a reboot away from Wi-Fi, remote control
returns once the phone is on Wi-Fi again).
