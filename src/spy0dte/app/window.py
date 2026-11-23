"""The Mac window around the dashboard, dressed like the Mac's own apps: the sidebar runs
the window's full height, under the traffic-light buttons, over the translucent sidebar
material, and the menu bar gets Go and Window menus with the usual shortcuts.

A web view takes every click, even where the title bar used to be. So the page tells the
window where its drag areas are (its headers, minus the buttons in them), and a clear
native layer over the page turns a press there into a window drag, and a double-click
into zoom, as a title bar does.

Everything here is looks: if any of it fails, the app still works in a plain window.
"""

from __future__ import annotations

import threading

import AppKit
from PyObjCTools import AppHelper

FRAME_NAME = "SPY Bot main window"  # macOS remembers the window's size and place under this

# Menu items: (title, key with ⌘, JavaScript to run); None is a separator line.
GO_MENU = [
    ("Go to Anything…", "k", "openPalette()"),
    None,
    ("Today", "1", "openDay('today')"),
    ("Yesterday", "", "show('yesterday')"),
    ("Scanner", "", "show('scanner')"),
    ("Performance", "2", "show('performance')"),
    ("Calculator", "", "show('calculator')"),
    ("Strategies", "3", "show('strategies')"),
    ("Big & Ordinary Days", "", "show('kinds')"),
    ("Swing Trades", "", "show('swing')"),
    ("Exit Lab", "4", "show('research')"),
    ("Conditions", "5", "show('conditions')"),
    ("Machine Learning", "6", "show('learning')"),
    ("News", "7", "show('news')"),
    ("Data & Service", "8", "show('data')"),
    ("Glossary", "9", "show('glossary')"),
    ("What's New", "0", "show('changes')"),
    ("Messages", "", "show('messages')"),
    ("Help: What to Do When…", "?", "show('help')"),
    None,
    ("Previous Day", "[", "stepDay(-1)"),
    ("Next Day", "]", "stepDay(1)"),
    None,
    ("Refresh", "r", "refresh()"),
    None,
    ("Keyboard Shortcuts", "", "showKeys()"),
]

# The page's drag areas and the holes in them (buttons, fields), as [left, top, width,
# height] in page points. The page sends new ones whenever its layout changes.
_regions: tuple[list, list] = ([], [])
_webview = None  # the page's WKWebView, for the menus
_keep = []  # menu targets: AppKit holds them weakly, so keep them alive here


class Bridge:
    """What the page can call, as `window.pywebview.api.NAME(...)`."""

    def __init__(self) -> None:
        self.dressed = threading.Event()
        self.vibrant = False
        self.ready = threading.Event()

    def chrome(self) -> dict:
        """How the window is dressed, so the page can match it."""
        self.dressed.wait(3)
        self.ready.set()
        return {"vibrant": self.vibrant}

    def drag_regions(self, drags: list, holes: list) -> None:
        global _regions
        _regions = ([tuple(r) for r in drags], [tuple(r) for r in holes])


def _inside(x: float, y: float, rects) -> bool:
    return any(left <= x < left + w and top <= y < top + h for left, top, w, h in rects)


class DragLayer(AppKit.NSView):
    """A clear layer over the page that takes presses only in the page's drag areas."""

    def isFlipped(self):
        return True  # y grows downward, as on the page

    def hitTest_(self, point):
        local = self.convertPoint_fromView_(point, self.superview())
        drags, holes = _regions
        if _inside(local.x, local.y, drags) and not _inside(local.x, local.y, holes):
            return self
        return None  # everywhere else, the page gets the click

    def acceptsFirstMouse_(self, event):
        return True  # drag a window in the background in one go, as with a title bar

    def mouseDown_(self, event):
        window = self.window()
        if event.clickCount() == 2:  # do what System Settings says a title bar does
            action = AppKit.NSUserDefaults.standardUserDefaults().stringForKey_(
                "AppleActionOnDoubleClick"
            )
            if action == "Minimize":
                window.performMiniaturize_(self)
            elif action != "None":
                window.performZoom_(self)
        else:
            window.performWindowDragWithEvent_(event)


class MenuTarget(AppKit.NSObject):
    def runScript_(self, item):
        if _webview is not None:
            _webview.evaluateJavaScript_completionHandler_(item.representedObject(), None)


def _add_menus() -> None:
    target = MenuTarget.alloc().init()
    _keep.append(target)
    main = AppKit.NSApp.mainMenu()

    go = AppKit.NSMenu.alloc().initWithTitle_("Go")
    for entry in GO_MENU:
        if entry is None:
            go.addItem_(AppKit.NSMenuItem.separatorItem())
            continue
        title, key, script = entry
        item = go.addItemWithTitle_action_keyEquivalent_(title, "runScript:", key)
        item.setTarget_(target)
        item.setRepresentedObject_(script)

    window = AppKit.NSMenu.alloc().initWithTitle_("Window")
    for title, action, key in [
        ("Minimize", "performMiniaturize:", "m"),
        ("Zoom", "performZoom:", ""),
        (None, None, None),
        ("Close", "performClose:", "w"),
        (None, None, None),
        ("Bring All to Front", "arrangeInFront:", ""),
    ]:
        if title is None:
            window.addItem_(AppKit.NSMenuItem.separatorItem())
        else:
            window.addItemWithTitle_action_keyEquivalent_(title, action, key)

    for menu in (go, window):
        holder = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            menu.title(), None, ""
        )
        holder.setSubmenu_(menu)
        main.addItem_(holder)
    AppKit.NSApp.setWindowsMenu_(window)


def _dress(ns_window, bridge: Bridge) -> None:
    """Runs on the main thread, before the window first shows."""
    global _webview
    try:
        content = ns_window.contentView()  # the WKWebView
        _webview = content
        ns_window.setStyleMask_(ns_window.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
        ns_window.setTitlebarAppearsTransparent_(True)
        ns_window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
        # pywebview paints the title bar a solid color; clear it so the page shows through.
        for view in content.superview().subviews():
            if "Titlebar" in type(view).__name__ and view.respondsToSelector_(
                "setBackgroundColor:"
            ):
                view.setBackgroundColor_(AppKit.NSColor.clearColor())
        ns_window.setTabbingMode_(AppKit.NSWindowTabbingModeDisallowed)
        ns_window.setFrameUsingName_(FRAME_NAME)
        ns_window.setFrameAutosaveName_(FRAME_NAME)

        layer = DragLayer.alloc().initWithFrame_(content.bounds())
        layer.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        content.addSubview_positioned_relativeTo_(layer, AppKit.NSWindowAbove, None)

        # The sidebar material, seen through the page where it leaves its background clear.
        material = AppKit.NSVisualEffectView.alloc().initWithFrame_(content.bounds())
        material.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        material.setMaterial_(AppKit.NSVisualEffectMaterialSidebar)
        material.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        material.setState_(AppKit.NSVisualEffectStateFollowsWindowActiveState)
        content.addSubview_positioned_relativeTo_(material, AppKit.NSWindowBelow, None)
        content.setValue_forKey_(False, "drawsBackground")
        bridge.vibrant = True

        _add_menus()
    except Exception as error:  # noqa: BLE001 - looks only; the plain window still works
        print(f"window: couldn't dress the window ({error})", flush=True)
    finally:
        bridge.dressed.set()


def open_when_loaded(window, bridge: Bridge) -> None:
    """Show `window` (created hidden) once its page has loaded and matched the window's
    dress, so it never flashes blank or changes look as it opens."""

    def run():
        window.events.loaded.wait(10)
        AppHelper.callAfter(_dress, window.native, bridge)
        bridge.ready.wait(3)
        window.show()

    threading.Thread(target=run, daemon=True).start()
