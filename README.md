<!--
Status: current. Last verified: 2026-12-25 (docs cleanup classification, not a live machine check).
Owner: this README owns the narrative only. The config files own every value:
versions, tuning numbers and package names live in .config/, manifests/ and
scripts/, and are never copied here. Docs index and write rules: AGENTS.md.
-->
# dotfiles: Omarchy and Hyprland setup on Arch Linux (Dell G15)

![The desktop: ASCII Paper wallpaper, Omarchy bar, nothing else](screenshots/desktop.png)

![Four seconds of the Drift wallpaper, recorded from the running setup](screenshots/drift.gif)

Personal dotfiles and Linux desktop setup (a Hyprland rice) by Gustavo Marcelino
(medhub): Omarchy on Arch Linux, Hyprland in Lua mode, on a Dell G15 5525. The Radeon
680M drives the laptop panel, the RTX 3050 owns the HDMI port. The wallpaper is not a
video: it is [ASCII Paper](https://cyoren.github.io/asciipaper/), an animated ASCII
renderer running as its own Wayland background layer.

Steal the parts you like: a glassy Quickshell bar layout with custom widgets, Hyprland
Lua config (monitors, gestures, bindings, plugins built from source), terminal configs
(kitty, alacritty, ghostty, foot), Neovim (LazyVim), tmux, btop and starship prompt,
shell startup files, package manifests, and a restore script with dry run and backups.
The full restore flow is at the bottom. If you only came for the animated ASCII
wallpaper, start with [ASCII Paper](https://cyoren.github.io/asciipaper/) and the
open source engine, [cYoren/asciipaper-engine](https://github.com/cYoren/asciipaper-engine).

## Highlights

- **Animated ASCII wallpaper** as a Wayland background layer, GPU rendered, pauses
  under fullscreen windows, 9 fps when idle.
- **Hyprland in Lua mode:** monitors, native touchpad gestures, bindings, look and
  feel, autostart, and compositor plugins built from source (autoscroll, kinetic
  scroll, touch gestures).
- **Omarchy bar:** glassy Quickshell bar with system stats, weather and a world clock
  widget, plus shell plugins for Alt+Tab previews and a Mission Control overview.
- **Hybrid GPU laptop tuning:** AMD iGPU for the panel and video decode, NVIDIA RTX
  3050 for HDMI, with the known sharp edges documented below.
- **Reproducible restore:** package manifests plus `scripts/restore.sh`, which overlays
  only the paths in this repo, never deletes unrelated files, and backs up every file
  it replaces.

## The wallpaper

ASCII Paper writes every frame on the GPU: one shader returns a colour and a brightness per
character cell, a glyph ramp turns that into text. It runs as a `systemd --user` unit pinned to the
background layer, so the compositor treats it as wallpaper and windows never fight it.

| Piece | Path |
|---|---|
| launcher | `~/.local/bin/asciipaper`, native renderer in `~/.local/bin/asciipaper-engine` |
| service | `.config/systemd/user/asciipaper.service`, `ASCIIPAPER_SERVICE=1`, `PartOf=graphical-session.target`, restarts on failure |
| tuning | `.config/asciipaper/engine.json` (that file owns the values, they are not copied here) |
| selected look | `.config/asciipaper/wallpaper` → `plasma-mine-9` |
| the look itself | `.local/share/asciipaper/user-wallpapers/plasma-mine-9.json` and `.glsl` |

`Drift` is what the screenshot shows: `dots` shape, cell 10, charset ` .:-=+*#%@`, an eight colour
palette on `#050507`, swirl interaction (strength 0.4, radius 0.25) so the pointer drags the field,
pace 0.3. The shader is 14 lines of demoscene plasma, and both files are in this repository.

```sh
asciipaper preview plasma-mine-9      # try it in a normal window
asciipaper set plasma-mine-9          # choose it and restart the service
systemctl --user status asciipaper
```

Omarchy's Background row (`SUPER + CTRL + SPACE`, or `wallpaper` in the launcher) is remapped in
`.config/omarchy/extensions/omarchy-menu.jsonc` to open the ASCII Paper studio. A still image behind
a live asciipaper layer never showed, so the row now opens the picker for the wallpaper that runs.

It is cheap by design: one full screen quad per frame, 9 fps when idle, and it pauses while a
fullscreen window covers the monitor, which on Hyprland includes the lock screen. On a 680M that
matters more than it sounds. `asciipaper layers` reports exactly what the running session is doing,
including whether it is paused and why.

ASCII Paper is free on Linux (tarball or PKGBUILD from the site above) and paid on the app stores.
If you came here for ricing, the reusable part is the engine:
[cYoren/asciipaper-engine](https://github.com/cYoren/asciipaper-engine) is public, MIT, and renders
the same JSON specs without the app.

## What is in here

| Path | What |
|---|---|
| `.config/hypr/` | Lua config: monitors, input and native gestures, bindings, look and feel, autostart, `autoscroll.lua`, `plugins-extra.lua`, `hyprsunset.conf` |
| `.config/omarchy/` | bar layout (`shell.json`: glassy, sysstats, weather and an `elsewhen` world clock), `bar/scripts/sysstats`, branding, hooks, and the two bar widgets I wrote |
| `.config/asciipaper/`, `.local/share/asciipaper/user-wallpapers/` | wallpaper tuning, choice and the Drift spec |
| `.config/systemd/user/asciipaper.service` | starts the wallpaper with the graphical session |
| `.config/opencode/codex/refresh.py`, `.config/systemd/user/codex-token-refresh.{service,timer}` | keeps the ChatGPT tokens behind the `codex-*` opencode providers alive, see below |
| `.config/{kitty,alacritty,ghostty,foot}/` | terminals |
| `.config/{nvim,tmux,btop,starship.toml,git/config}` | LazyVim, tmux, btop, prompt, git identity and credential helper |
| `.local/bin/dev`, `.local/bin/dev-sync` | project launcher (`fzf` over every repo, runs it by type) and a fast-forward-only sync of every checkout |
| `.bashrc`, `.bash_profile`, `.profile`, `.zshrc`, `.local/bin/env*` | shell startup; paths use `$HOME`, never a hard coded user |
| `etc/modprobe.d/nvidia.conf` | NVIDIA runtime power management (installed by hand, see below) |
| `manifests/` | native packages, foreign packages, wallpaper runtime dependencies |
| `scripts/` | `restore.sh`, `capture-manifests.sh`, `configure-codex-astra.py`, `opencode-defaults.py`, `profile-prompts.py` |
| `archive/` | the previous Debian, Plasma and Nix setup |

## The Codex tokens

The `codex-1` … `codex-5` providers in `.config/opencode/opencode.json` each authenticate with a
static ChatGPT access token, read from `~/.config/opencode/codex/<n>.token` through opencode's
`{file:…}` key. A static token cannot renew itself: once the backend invalidates it, every model
behind those providers fails until someone signs in again by hand, and the file still looks valid
because its JWT expiry is in the future.

Every slot is its own seat in the same ChatGPT Team workspace, so all five share one
workspace account ID. That ID cannot tell the seats apart; only the Codex home that signed each
seat in can. `meta.json` maps each slot to its home (`"home"`, default `~/.codex`):

```json
{"1": {"home": "~/.config/opencode/codex/homes/1"}, "4": {"home": "~/.codex"}}
```

Neither `opencode.json` nor `meta.json` is in this repo: they name the seats' workspace and are
written on the machine. Create `meta.json` as above before relying on the timer; until it exists
the service is skipped (`ConditionPathExists`), so a fresh restore stays quiet instead of failing.

`refresh.py` refreshes each home through Codex's own OAuth client, `app_EMoamEEZ73f0CkXaXp7hrann`
at `https://auth.openai.com/oauth/token`, writes the rotated refresh token back to that home's
`auth.json` (so the Codex CLI keeps its login), and gives the access token only to the slots that
name that home. A slot whose home is not signed in keeps its old token and is reported, never
filled with another seat's token. Two slots on one home, or two homes signed in as the same user,
are reported as one seat with one quota. Everything lands in `refresh-status.json`.

`codex-token-refresh.timer` runs it every six hours and three minutes after boot; it refreshes a
token once it has eight hours or less left, so no token can lapse between two runs and most runs cost
nothing. `scripts/restore.sh` enables the timer; on a machine set up by hand:

```sh
systemctl --user enable --now codex-token-refresh.timer
~/.config/opencode/codex/refresh.py --force --verify   # refresh now, prove every slot still answers
cat ~/.config/opencode/codex/refresh-status.json
python3 ~/.config/opencode/codex/test_refresh.py       # offline check, no network
```

The tokens themselves are not in this repository. Sign each seat in once, in its own home, then
let the script copy the tokens into the slots. Open the printed link in a private window and sign in
as that slot's seat:

```sh
CODEX_HOME=~/.config/opencode/codex/homes/1 codex login --device-auth   # repeat for 2, 3, 5; 4 is ~/.codex
~/.config/opencode/codex/refresh.py --verify
```

`omarchy-agent-account-add codex` cannot add these seats: it tells accounts apart by the workspace
account ID, so it rejects every other seat of the same Team as the main account.

When `refresh-status.json` reports HTTP 400 or 401 for a slot, its refresh token is dead; the
status names the `CODEX_HOME=… codex login --device-auth` command that fixes it.

## Mine and not mine

Mine: everything in `hypr/`, the bar layout, `sysstats`, the two `gus.*` bar widgets, `dev` and
`dev-sync`, the Drift wallpaper, the print of this README.

Not mine, and not copied here: the four shell plugins I run are other people's work, installed with
`omarchy plugin add <url> --enable`:

```sh
omarchy plugin add https://github.com/piyush97/omaswitch.git --enable                     # Alt+Tab with previews
omarchy plugin add https://github.com/zzwong/omarchy-stage --enable                     # Mission Control overview
omarchy plugin add https://github.com/bobby-nicholas/omaland --enable                   # visual look editor
omarchy plugin add https://github.com/Shavanced/omarchy-notification-center-plugin.git --enable
```

The compositor plugins are built from source against the installed Hyprland and loaded by
`.config/hypr/autoscroll.lua` and `.config/hypr/plugins-extra.lua`. Rebuild them after every
Hyprland update, the commands are in the comments of those two files:

- [estebanhiram/hypr-autoscroll](https://github.com/estebanhiram/hypr-autoscroll): middle click autoscroll, `SUPER + A` toggles it off for terminals
- [savonovv/hypr-kinetic-scroll](https://github.com/savonovv/hypr-kinetic-scroll): inertial scrolling
- [horriblename/hyprgrass](https://github.com/horriblename/hyprgrass): loaded, but this laptop has no touchscreen so its gestures never fire; touchpad gestures are native Hyprland ones in `input.lua`

## Restore

Start from a working Omarchy install with network, a user account, and `yay`. On a bare Arch install
add the Omarchy and BlackArch repositories first, the package lists assume they exist.

```bash
git clone https://github.com/cYoren/dotfiles.git ~/Documents/dotfiles
cd ~/Documents/dotfiles
sudo pacman -S --needed - < manifests/pacman-explicit.txt
yay -S --needed - < manifests/aur.txt
sudo pacman -S --needed - < manifests/runtime-dependencies.txt
./scripts/restore.sh --dry-run
./scripts/restore.sh
```

`restore.sh` overlays only the paths in this repository, never deletes unrelated files, and keeps the
previous version of every replaced file under `~/.local/state/dotfiles-restore-backups/<stamp>/`.
It also enables `asciipaper.service`, which starts with the next graphical session. The wallpaper
needs `gtk4-layer-shell`, `python-gobject` and `webkit2gtk-4.1` (in `runtime-dependencies.txt`), and
the app itself: install it from [the site](https://cyoren.github.io/asciipaper/).

System level, by hand, because none of it can live in `$HOME`:

```bash
sudo install -Dm644 etc/modprobe.d/nvidia.conf /etc/modprobe.d/nvidia.conf
```

Kernel command line on this laptop: `acpi_backlight=native amdgpu.dcdebugmask=0x10`. `acpi_backlight`
gives the brightness keys back to `amdgpu_bl0` (a bogus `nvidia_wmi_ec_backlight` device was hiding
it), `dcdebugmask=0x10` disables PSR to stop recurring DMCUB errors. Check the bootloader before
copying either.

Known sharp edge, since it looks like an Omarchy bug: `hyprland.lua` exports
`__GLX_VENDOR_LIBRARY_NAME=mesa` so video decodes on the iGPU instead of crossing GPUs and going
black. Steam Linux Runtime games that bundle their own `libstdc++` crash with it (CS2 segfaults at
the main menu). Fix per game with the launch option `env -u __GLX_VENDOR_LIBRARY_NAME %command%`.

## Refresh the package lists

After installing or removing software on purpose:

```bash
./scripts/capture-manifests.sh
```

It records package names, not versions. Review the diff before committing, and never add tokens,
private keys, browser data or other credentials to this public repository.

## Archive

`archive/debian-plasma-hyprland-nix/` is the previous Debian setup: KDE Plasma, Hyprland through Nix
Home Manager, its own manifests and the older ASCII wallpapers. Its README describes that restore
flow. Nothing in it is active on this machine.

## License

MIT, see [LICENSE](LICENSE). Copyright Gustavo Marcelino (medhub). Third party plugins
and tools keep their own licenses, see Mine and not mine above.
