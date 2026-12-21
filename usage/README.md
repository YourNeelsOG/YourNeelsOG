# AI usage card

Each computer runs `collect.py` once a day. It reads Claude, Grok and Codex logs and uploads
`machines/<name>.json` to the `usage-data` branch. The daily profile workflow adds all machines
together and draws `assets/ai-usage.svg`.

Only dates, tool names, model names and token counts leave a computer. No prompts, code, file
paths, project names or session ids. Model names that are not plain names become `other`.

Old transcripts can disappear, so each upload keeps the larger count of every day it
already stored, and old days also come from each install's `stats-cache.json` when that file
is present.

## Set up a computer

Needs Python 3 (standard library only).

1. Make a token: GitHub > Settings > Developer settings > Fine-grained tokens > Generate.
   Repository access: only `YourNeelsOG/YourNeelsOG`. Permissions: Contents, read and write.
   Expiry: up to 1 year. (On a computer where `gh` is signed in as you, you can skip this.)
2. Trial run, uploads nothing:

   ```sh
   python3 usage/collect.py --machine office --out usage-trial.json
   ```

3. Schedule it daily, with the token in `AI_USAGE_TOKEN`. Pick the block for the OS.

### Linux (systemd user timer)

```sh
mkdir -p ~/.config/ai-usage ~/.config/systemd/user
cp usage/collect.py ~/.config/ai-usage/
printf 'AI_USAGE_TOKEN=%s\n' 'PASTE_TOKEN' > ~/.config/ai-usage/env && chmod 600 ~/.config/ai-usage/env
cat > ~/.config/systemd/user/ai-usage.service <<'EOF'
[Unit]
Description=Upload daily AI usage totals

[Service]
Type=oneshot
EnvironmentFile=%h/.config/ai-usage/env
ExecStart=/usr/bin/python3 -I %h/.config/ai-usage/collect.py --machine office
EOF
cat > ~/.config/systemd/user/ai-usage.timer <<'EOF'
[Unit]
Description=Upload daily AI usage totals

[Timer]
OnCalendar=*-*-* 05:30
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload && systemctl --user enable --now ai-usage.timer
systemctl --user start ai-usage.service && journalctl --user -u ai-usage -n 5
```

### macOS (cron)

```sh
mkdir -p ~/.ai-usage && cp usage/collect.py ~/.ai-usage/
( crontab -l 2>/dev/null; echo '30 5 * * * AI_USAGE_TOKEN=PASTE_TOKEN /usr/bin/python3 -I ~/.ai-usage/collect.py --machine office >> ~/.ai-usage/log 2>&1' ) | crontab -
```

If the log says it cannot read `~/.claude`, give `/usr/sbin/cron` Full Disk Access in
System Settings > Privacy & Security.

### Windows (Task Scheduler, PowerShell)

```powershell
New-Item -ItemType Directory -Force "$HOME\.ai-usage" | Out-Null
Copy-Item usage\collect.py "$HOME\.ai-usage\"
[Environment]::SetEnvironmentVariable("AI_USAGE_TOKEN", "PASTE_TOKEN", "User")
$py = (Get-Command python).Source
$action = New-ScheduledTaskAction -Execute $py -Argument "-I `"$HOME\.ai-usage\collect.py`" --machine office"
$trigger = New-ScheduledTaskTrigger -Daily -At 5:30am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
Register-ScheduledTask -TaskName "AI usage" -Action $action -Trigger $trigger -Settings $settings
Start-ScheduledTask -TaskName "AI usage"
```
