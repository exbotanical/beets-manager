# Mirrors beets 2.14.1 beets/plugins.py for what beets-manager uses; beets types each
# listener as Callable[[Unpack[TypedDict]], ...] (beets/plugins.py:298-427), which
# type checkers read as one argument of unknown type.

from collections.abc import Callable, Iterable

from beets.events import EventType
from confuse import Subview
from mediafile import MediaField

# beets calls a listener with the event's arguments as keywords.
type Listener = Callable[..., object]

class BeetsPlugin:
    name: str
    config: Subview
    def __init__(self, name: str | None = None) -> None: ...
    def register_listener(self, event: EventType, func: Listener) -> None: ...
    def add_media_field(self, name: str, descriptor: MediaField) -> None: ...

def load_plugins() -> None: ...
def find_plugins() -> Iterable[BeetsPlugin]: ...
def send(event: EventType, **arguments: object) -> list[object]: ...
def template_funcs() -> dict[str, Callable[[str], object]]: ...
