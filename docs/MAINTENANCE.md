# Safe maintenance

- Run `bash scripts/status-server.sh` and read private lifecycle state at
  `~/.local/state/junkyard-edge/server.json`. Never publish the key file.
- Stop with `bash scripts/stop-server.sh`; restart manually. Use `LLM_THREADS=2` if 4 is slow/unstable.
- Repeat preflight before larger models. Close ordinary apps rather than removing system apps.
- Keep the phone ventilated. If it becomes uncomfortably hot, stop inference and let it cool;
  inspect battery condition before prolonged use. Battery temperature is not CPU temperature.
- Keep Termux in the foreground for the baseline. Observe background limits without disabling
  Android safety mechanisms. No boot hook is installed; `boot/start-lab.sh` is a no-op.
- Update trusted Termux packages deliberately and repeat flag/auth checks after updates.
- Recheck SHA256 after model transfer. A corrupt model is never silently trusted or overwritten.
- Raw inference logs are discarded by default to avoid retaining private prompts. For debugging,
  capture preflight, binary version/help and lifecycle status; use a public synthetic prompt.
  Any manual raw stderr capture should be private and reviewed before sharing.

The previous upstream system-app cleanup and verifier-bypass instructions are not part of
this adaptation. Historical content remains attributable through upstream Git history.
