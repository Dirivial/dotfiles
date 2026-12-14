# dotfiles

Dotfiles I want to save for future computers or if something happens with my current one or if I decide to switch distro.

## Programs

### Install yay

```bash
sudo pacman -S --needed git base-devel && git clone <https://aur.archlinux.org/yay.git> && cd yay && makepkg -si
```

### Pacman

- alacritty
- zsh
- awww (handles wallpaper)
- gimp
- libwacom (for wacom tablet)
- wtype (emoji pasting)

### AUR

- wlogout
- chrome-bin
- visual-studio-code-bin

### Other

- [oh-my-zsh](https://ohmyz.sh/)
- tpm
- git clone <https://github.com/tmux-plugins/tpm> ~/.tmux/plugins/tpm
- tmux source ~/.tmux.conf
- (Ctrl + a) -> (Shift + i) to install plugins

## Codex Accounts

The Nix home setup installs `codex-account` and zsh helpers for switching
between Codex accounts without re-login loops.

- `codex-use personal` uses the existing `~/.codex`
- `codex-use work` uses `~/.codex-work`
- `codex-work login` logs in the work account the first time
- `codex-account list` shows which account is active

Inside the Codex microVM, `personal` stays on the mounted `~/.codex` state and
`work` lives under `~/.codex/accounts/work`, so switching accounts does not
change the VM mount source. Because the VM cannot complete the browser login
flow, missing account credentials are seeded from the host when it starts. If
both the host and VM have credentials, the host copy is used only when its
`last_refresh` timestamp is newer; otherwise the persistent VM copy is kept.
Use a given account in either the host or the VM at one time, not both: refresh
tokens rotate when used.

## Codex SSH access to other devices

The host runs a separate SSH agent for the microVM. It holds only the dedicated
`~/.ssh/id_ed25519_codex` key; your normal agent continues to authenticate your
own SSH logins. The VM can authenticate with the dedicated key only on devices
where you install its public key. It has that remote account's permissions,
including any sudo access granted to `admin`.

Apply the Home Manager configuration with your normal NixOS rebuild. Then run
these commands on the host:

```sh
codex-ssh init                    # Once per host; choose a passphrase when prompted
codex-ssh unlock                  # Load the key after login or whenever it is locked
codex-ssh add 100.64.0.10          # Uses existing access to admin@100.64.0.10
codex-ssh add device.tailnet.ts.net
codex-ssh connect                 # Open an SSH session into codex.microvm
```

Inside that new VM session, use `ssh admin@100.64.0.10` or the device's Tailscale
name. The private key stays on the host. `codex-ssh status` shows the dedicated
agent's key, and `codex-ssh lock` clears it by stopping that agent. Unlock it
before connecting to the VM. Ordinary `ssh codex.microvm` also forwards only
the dedicated agent after applying the updated SSH configuration.
Disconnect old forwarded SSH sessions and reconnect to remove their access to
the normal agent; existing tmux processes may also need their `SSH_AUTH_SOCK`
updated from the new SSH session.

`add` runs `ssh-copy-id` with this specific public key and forwarding disabled.
It defaults to `admin@host`; an explicit `user@host` is also accepted. NixOS
allows `~/.ssh/authorized_keys` by default, so this addition survives ordinary
rebuilds. If a device disables `services.openssh.authorizedKeysInHomedir`, run
`codex-ssh nixos` and add its output to the device's NixOS configuration instead,
then rebuild that device. `codex-ssh public-key` prints the public key for other
declarative setups. Remove the key from the device to revoke its authorization.

Set `CODEX_SSH_KEY` to use another dedicated key path. Keep the same value when
initializing, unlocking, and uploading. The helper refuses to connect if the
dedicated agent contains any additional keys. See the
[OpenSSH forwarding documentation](https://man.openbsd.org/ssh_config#ForwardAgent)
for how the separate forwarding socket works.

Revoke access to a device with `codex-ssh remove <ip-or-tailscale-name>` (or
`codex-ssh remove admin@<address>`). This uses your normal SSH credentials,
removes only entries matching the dedicated key's fingerprint from the remote
`~/.ssh/authorized_keys`, and preserves other keys, comments, and permissions.
Running it again is safe. If the key is also in NixOS-managed authorized keys,
the command reports that you must remove it from the device's NixOS
configuration and rebuild to finish revoking access. Existing authenticated SSH
connections continue until disconnected.
