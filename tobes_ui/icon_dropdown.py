"""Provides IconDropdown menu."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.tooltip import ToolTip

# pylint: disable=too-many-instance-attributes


class IconDropdown(ttk.Frame):  # pylint: disable=too-many-ancestors
    """Dropdown with icons.

    All sizes come from Tk's own geometry management:
    - the closed button is as wide as the widest item;
    - popup rows are ttk.Buttons with the same metrics, so they are exactly
      as tall as the closed button;
    - the popup is at least as wide as the widget.

    All colors come from the active ttk theme.
    """

    PAD_X = 12
    PAD_Y = 3
    AQUA_PAD_X = 8
    AQUA_PAD_Y = 2
    POPUP_BORDER = 1

    STYLE = "IconDropdown.TButton"
    ROW_STYLE = "Row.IconDropdown.TButton"

    def __init__(
        self,
        parent,
        items,
        on_change=None,
        *,
        bind_shortcuts=True,
        **kwargs,
    ):
        super().__init__(parent, **kwargs)

        if not items:
            raise ValueError("items must not be empty")

        self._items = list(items)
        self._images = [self._load_icon(item["icon"]) for item in self._items]
        self._on_change = on_change

        self._selected = 0
        self._active = 0
        self._popup = None
        self._rows = []
        self._click_cmd = None

        self._setup_styles()

        self.button = ttk.Button(
            self,
            style=self.STYLE,
            compound="left",
            width=0,
            command=self.toggle,
            takefocus=False,
        )
        self.button.grid(row=0, column=0, sticky="nsew")
        if any(i.get('tooltip', None) for i in self._items):
            ToolTip(self.button, lambda: self.selected.get('tooltip', '...'))

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # Let Tk compute each item's natural button width; reserve the widest.
        widest = 0
        for index in range(len(self._items)):
            self._render_button(index)
            self.button.update_idletasks()
            widest = max(widest, self.button.winfo_reqwidth())
        self._render_button(self._selected)
        self.grid_columnconfigure(0, minsize=widest)

        self.bind("<Destroy>", self._on_destroy, add="+")

        # Map key shortcuts
        if bind_shortcuts:
            tl = parent.winfo_toplevel()
            for index, item in enumerate(self._items):
                for key in list(item.get('key_shortcuts', [])):
                    tl.bind(
                        key,
                        lambda _e, i=index: self._select_if_enabled(i),
                    )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def disabled(self):
        """Getter for disabled state."""
        return self.button.instate(['disabled'])

    @disabled.setter
    def disabled(self, disabled):
        """Setter for disabled state."""
        self.button.state(['disabled' if disabled else '!disabled'])

    @property
    def selected(self):
        """Returns selected item."""
        return self._items[self._selected]

    @property
    def selected_index(self):
        """Returns selected index."""
        return self._selected

    def select(self, index, suppress_callback=False):
        """Selects given index, potentially suppressing callback."""
        if not 0 <= index < len(self._items):
            raise IndexError(index)

        changed = index != self._selected

        self._selected = index
        self._render_button(index)
        self.close()

        if changed and self._on_change is not None:
            if not suppress_callback:
                self._on_change(self.selected)

    def toggle(self):
        """Toggles the popup open/close."""
        if self._popup is None:
            self.open()
        else:
            self.close()

    def open(self):
        """Opens the popup."""
        if self._popup is not None:
            return

        self._active = self._selected

        popup = tk.Toplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.configure(background=self._border_color())
        self._popup = popup

        menu = ttk.Frame(popup)
        menu.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=self.POPUP_BORDER,
            pady=self.POPUP_BORDER,
        )

        popup.grid_rowconfigure(0, weight=1)
        popup.grid_columnconfigure(0, weight=1)

        # Inner width == widget width; the border sits outside of it.
        menu.grid_columnconfigure(
            0,
            weight=1,
            minsize=max(self.winfo_width(), self.winfo_reqwidth()),
        )

        self._rows = []
        for index, item in enumerate(self._items):
            row = ttk.Button(
                menu,
                style=self.ROW_STYLE,
                image=self._images[index],
                text=item["name"],
                compound="left",
                width=0,
                takefocus=False,
                command=lambda i=index: self.select(i),
            )
            row.grid(row=index, column=0, sticky="ew")
            row.bind("<Enter>", lambda _e, i=index: self._set_active(i))
            self._rows.append(row)

            tt = item.get("tooltip", None)
            if tt:
                ToolTip(row, text=tt)

        self._paint()

        # <Leave> on the toplevel is seen through every descendant's bindtags.
        popup.bind("<Leave>", self._on_popup_leave)

        self._place(popup)
        popup.deiconify()
        popup.lift()

        self._bind_outside_click()

    def close(self):
        """Closes the popup."""
        popup, self._popup = self._popup, None
        self._rows = []

        self._unbind_outside_click()

        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def reload_icons(self) -> None:
        """Reload icons at current display DPI and recompute reserved button width."""
        self.close()
        self._images = [self._load_icon(item["icon"]) for item in self._items]
        widest = 0
        for index in range(len(self._items)):
            self._render_button(index)
            self.button.update_idletasks()
            widest = max(widest, self.button.winfo_reqwidth())
        self._render_button(self._selected)
        self.grid_columnconfigure(0, minsize=widest)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _select_if_enabled(self, index):
        if not self.disabled:
            self.select(index)

    def _aqua_row_colors(self, style):
        normal_bg = str(style.lookup(".", "background") or "systemWindowBackgroundColor")
        normal_fg = str(style.lookup(".", "foreground") or "systemLabelColor")
        try:
            self.winfo_rgb("systemSelectedContentBackgroundColor")
            self.winfo_rgb("systemAlternateSelectedControlTextColor")
            active_bg = "systemSelectedContentBackgroundColor"
            active_fg = "systemAlternateSelectedControlTextColor"
        except (AttributeError, tk.TclError):
            active_bg = str(
                style.lookup(".", "selectbackground")
                or "systemSelectedTextBackgroundColor"
            )
            active_fg = str(
                style.lookup(".", "selectforeground")
                or "systemSelectedTextColor"
            )
        return normal_bg, normal_fg, active_bg, active_fg

    def _setup_styles(self):
        style = ttk.Style(self)
        theme_use = getattr(style, "theme_use", None)
        if callable(theme_use) and theme_use() == "aqua":
            style.layout(self.STYLE, style.layout("Toolbutton"))
            style.configure(
                self.STYLE,
                anchor="w",
                padding=(self.AQUA_PAD_X, self.AQUA_PAD_Y),
                width=0,
            )
            style.layout(
                self.ROW_STYLE,
                [(
                    "Row.IconDropdown.field",
                    {
                        "sticky": "nswe",
                        "children": [(
                            "Button.padding",
                            {
                                "sticky": "nswe",
                                "children": [("Button.label", {"sticky": "nswe"})],
                            },
                        )],
                    },
                )],
            )
            normal_bg, normal_fg, active_bg, active_fg = self._aqua_row_colors(style)
            style.configure(
                self.ROW_STYLE,
                anchor="w",
                padding=(self.PAD_X, self.PAD_Y),
                width=0,
                fieldbackground=normal_bg,
                foreground=normal_fg,
            )
            style.map(
                self.ROW_STYLE,
                fieldbackground=[("active", active_bg), ("pressed", active_bg)],
                foreground=[("active", active_fg), ("pressed", active_fg)],
            )
            return

        style.configure(
            self.STYLE,
            anchor="w",
            padding=(self.PAD_X, self.PAD_Y),
            relief="flat",
        )
        style.configure(self.ROW_STYLE, relief="flat")
        style.map(
            self.ROW_STYLE,
            relief=[("pressed", "flat"), ("!pressed", "flat")],
        )

    def _load_icon(self, icon):
        if callable(icon):
            return icon()
        if isinstance(icon, tk.PhotoImage):
            return icon
        return tk.PhotoImage(file=icon)

    def _render_button(self, index):
        self.button.configure(
            image=self._images[index],
            text=self._items[index]["name"],
        )

    def _place(self, popup):
        popup.update_idletasks()

        width = popup.winfo_reqwidth()
        height = popup.winfo_reqheight()

        x = self.winfo_rootx() - self.POPUP_BORDER
        y = self.winfo_rooty() + self.winfo_height()

        if y + height > self.winfo_screenheight():
            above = self.winfo_rooty() - height
            if above >= 0:
                y = above

        x = max(0, min(x, self.winfo_screenwidth() - width))

        popup.geometry(f"+{x}+{y}")

    def _set_active(self, index):
        if index != self._active:
            self._active = index
            self._paint()

    def _paint(self):
        for index, row in enumerate(self._rows):
            row.state(["active" if index == self._active else "!active"])

    def _path_in_popup(self, path):
        popup = str(self._popup)
        return path == popup or path.startswith(popup + ".")

    def _on_popup_leave(self, event):
        if self._popup is None:
            return

        # ttk's TButton class bindings clear the "active" state on <Leave>
        # (after the row's own bindings, before this toplevel binding), so
        # re-assert the tracked state first.
        self._paint()

        # Pointer moving between rows also fires <Leave>; only reset when it
        # really left the popup.
        under = str(
            self.tk.call(
                "winfo", "containing", "-displayof", str(self._popup),
                event.x_root, event.y_root,
            )
        )
        if under and self._path_in_popup(under):
            return

        self._active = self._selected
        self._paint()

    def _border_color(self):
        style = ttk.Style(self)
        for name, option in (
            ("TEntry", "bordercolor"),
            ("TButton", "bordercolor"),
            (".", "foreground"),
        ):
            color = str(style.lookup(name, option))
            if color:
                return color
        return "black"

    # --- outside-click handling ---------------------------------------
    # Bound on the "all" bindtag through Tcl so that removal only affects
    # this widget's script (Misc.unbind_all() would drop every <Button-1>
    # binding of every widget in the application).

    def _bind_outside_click(self):
        self._click_cmd = self.register(self._on_global_click)
        self.tk.call("bind", "all", "<Button-1>", f"+{self._click_cmd} %W")

    def _unbind_outside_click(self):
        cmd, self._click_cmd = self._click_cmd, None
        if cmd is None:
            return

        try:
            script = str(self.tk.call("bind", "all", "<Button-1>"))
            kept = [line for line in script.split("\n") if cmd not in line]
            self.tk.call("bind", "all", "<Button-1>", "\n".join(kept))
        except tk.TclError:
            pass

        self.deletecommand(cmd)

    def _on_global_click(self, path):
        if self._popup is None:
            return

        # The main button toggles on its own.
        if path == str(self.button):
            return

        if self._path_in_popup(path):
            return

        self.close()

    def _on_destroy(self, event):
        if event.widget is self:
            self.close()


if __name__ == "__main__":
    from pathlib import Path

    def main():
        """Zee main."""
        root = tk.Tk()
        root.title("Icon dropdown")

        icons = Path(__file__).resolve().parent / "icons"
        items = [
            {"name": "CIE1931", "icon": icons / "cie1931_graph.png", "key_shortcuts": ["a"]},
            {"name": "Spectrum", "icon": icons / "spectrum_graph.png", "key_shortcuts": ["b"]},
            {"name": "TM30", "icon": icons / "tm30_graph.png", "key_shortcuts": ["c"]},
            {"name": "Overlay", "icon": icons / "overlay_graph.png", "key_shortcuts": ["d"]},
        ]

        dropdown = IconDropdown(
            root,
            items,
            on_change=lambda item: print(item["name"]),
        )
        dropdown.grid(row=0, column=0, padx=30, pady=30)

        root.mainloop()

    main()
