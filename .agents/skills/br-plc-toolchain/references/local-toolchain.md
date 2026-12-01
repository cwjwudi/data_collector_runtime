# Local Toolchain Binding

The launcher must know where the `br_device_autodev` toolchain checkout lives. Resolve it in this order:

1. Environment variable `BR_PLC_TOOLCHAIN_ROOT` = directory containing `plc-cli.cmd` (recommended, set once per machine, e.g. `setx BR_PLC_TOOLCHAIN_ROOT "<path>\br_device_autodev"`).
2. `plc-cli` already available on `PATH` (use it directly instead of the launcher).

Derived paths (`<TOOLCHAIN_ROOT>` = the value of `BR_PLC_TOOLCHAIN_ROOT`):

- **CLI Launcher**: `<TOOLCHAIN_ROOT>\plc-cli.cmd`
- **Python Runtime (for PviClient SDK)**: `<TOOLCHAIN_ROOT>\.venv\Scripts\python.exe` (set up by the toolchain if missing)
- **SDK PYTHONPATH**: `<TOOLCHAIN_ROOT>\src` (only needed if the SDK is not editable-installed)
