# Work after Preview 35

1. Use an actual consumer to evaluate the layout and ownership of
   records shared with external libraries. Keep unsafe declarations
   explicit and prevent borrowed pointers from acquiring an implied
   lifetime extension.
2. Repeat [the paired trial](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#model-trial)
   with a stronger model and unseen tasks. Record success, retries
   and the token fields the service exposes.

Preserve [bootstrap reproducibility](selfhost.md) and [standalone
dependencies](../tests/runtime_deps.py) on both hosts.
