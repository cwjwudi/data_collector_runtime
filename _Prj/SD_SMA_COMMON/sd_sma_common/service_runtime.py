"""Run a managed ASGI service with a stop request that also works without a console."""
import os
import sys
from pathlib import Path

import uvicorn

HOST_STOP_SECONDS = 180
HTTP_STOP_SECONDS = 15
SERVICE_STOP_SECONDS = 205


class ManagedServer(uvicorn.Server):
    def __init__(self, config, stop_file: Path):
        super().__init__(config)
        self.stop_file = stop_file

    async def on_tick(self, counter: int) -> bool:
        return self.stop_file.is_file() or await super().on_tick(counter)


def main() -> int:
    app, host, port = sys.argv[1:]
    stop_file = Path(os.environ['SD_SMA_SERVICE_STOP_FILE'])
    server = ManagedServer(uvicorn.Config(app, host=host, port=int(port),
                                          timeout_graceful_shutdown=HTTP_STOP_SECONDS), stop_file)
    server.run()
    if not server.started:
        return 1
    result = stop_file.with_suffix('.result')
    if result.is_file():
        return int(result.read_text(encoding='ascii'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
