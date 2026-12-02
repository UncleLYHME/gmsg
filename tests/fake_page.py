"""In-memory stand-in for the Playwright page used by the automation backend.

It models just enough of Google Messages for Web to observe what gmsg decides
to do: which conversation it opens, what it types, and whether it presses send.
Nothing here talks to a browser.
"""
from __future__ import annotations

from gmsg.backends import playwright as backend

MESSAGES_URL = "https://messages.google.com/web/conversations"


class FakeElement:
    def __init__(self, *, text="", attributes=None, visible=True, enabled=True, on_click=None, on_fill=None):
        self.text = text
        self.attributes = dict(attributes or {})
        self.visible = visible
        self.enabled = enabled
        self.value = ""
        self._on_click = on_click
        self._on_fill = on_fill

    def is_visible(self) -> bool:
        return self.visible

    def is_enabled(self) -> bool:
        return self.enabled

    def inner_text(self, timeout=None) -> str:
        return self.text

    def get_attribute(self, name):
        return self.attributes.get(name)

    def focus(self) -> None:
        pass

    def click(self, timeout=None) -> None:
        if self._on_click:
            self._on_click(self)

    def fill(self, value: str) -> None:
        self.value = value
        if self._on_fill:
            self._on_fill(self)


class FakeLocator:
    """A live query: it re-reads the page each time, like a Playwright locator."""

    def __init__(self, elements):
        self._elements = elements

    def count(self) -> int:
        return len(self._elements())

    def nth(self, index: int) -> FakeElement:
        return self._elements()[index]

    def inner_text(self, timeout=None) -> str:
        return "\n".join(element.text for element in self._elements())


class FakeMessagesPage:
    """A paired Messages for Web tab with one conversation link per title.

    ``actions`` records, in order, what the automation did to the page:
    ``("open", title)``, ``("compose", title, text)`` and ``("press-send",)``.
    """

    def __init__(self, titles=("Test Chat",), *, url=MESSAGES_URL, composer_prefix="Type an RCS message to"):
        self.url = url
        self.body_text = "Conversations"
        self.composer_prefix = composer_prefix
        self.chats = [self.chat(title) for title in titles]
        self.composers: list[FakeElement] = []
        self.send_buttons = [self.send_button()]
        self.outgoing: list[str] = []  # bodies of this account's messages in the open conversation
        self.delivers = True  # False: the page ignores the send click
        self.actions: list[tuple] = []
        self.on_open = None  # optional hook, run after a conversation link is clicked
        self.on_wait = None  # optional hook, run on every wait_for_timeout
        self.waited_ms = 0

    def chat(self, title: str, *, visible: bool = True) -> FakeElement:
        return FakeElement(
            text=f"{title}\nlatest preview",
            visible=visible,
            on_click=lambda _element: self._open(title),
        )

    def send_button(self, *, visible: bool = True, enabled: bool = True) -> FakeElement:
        return FakeElement(visible=visible, enabled=enabled, on_click=self._press_send)

    def show_composer(self, title: str) -> None:
        self.composers = [
            FakeElement(
                attributes={"aria-label": f"{self.composer_prefix} {title}"},
                on_fill=lambda element: self.actions.append(("compose", title, element.value)),
            )
        ]

    def _open(self, title: str) -> None:
        self.actions.append(("open", title))
        self.show_composer(title)
        if self.on_open:
            self.on_open()

    def _press_send(self, _button: FakeElement) -> None:
        self.actions.append(("press-send",))
        if self.delivers and self.composers:
            composer = self.composers[0]
            self.outgoing.append(composer.value)
            composer.value = ""

    # --- the slice of the Playwright page API the backend uses ---

    def locator(self, selector: str) -> FakeLocator:
        if "role='option'" in selector:
            return FakeLocator(lambda: self.chats)
        if selector.startswith("textarea"):
            return FakeLocator(lambda: self.composers)
        if selector.startswith("button"):
            return FakeLocator(lambda: self.send_buttons)
        if selector == "body":
            return FakeLocator(lambda: [FakeElement(text=self.body_text)])
        raise AssertionError(f"unexpected selector: {selector}")

    def wait_for_selector(self, selector: str, timeout=None) -> None:
        if not self.locator(selector).count():
            raise backend.PWTimeout(f"no element for {selector}")

    def wait_for_timeout(self, milliseconds: int) -> None:
        self.waited_ms += milliseconds
        if self.on_wait:
            self.on_wait()

    def evaluate(self, script: str):
        if "mws-conversation-message-item" in script:
            return list(self.outgoing)
        raise AssertionError(f"unexpected page script: {script[:80]}")

    def title(self) -> str:
        return "Google Messages for web"
