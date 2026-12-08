"""ToolTip class."""

# pylint: disable=invalid-name

import tkinter as tk


class ToolTip:
    """Tool tip widget for arbitrary Tk element."""

    def __init__(self, widget, text, delay=500, above=False):
        self.widget = widget
        self.text = text
        self.delay = delay  # milliseconds
        self.tooltip = None
        self.after_id = None
        self.above = above

        self.widget.bind("<Enter>", self.schedule, add="+")
        self.widget.bind("<Leave>", self.hide_tooltip, add="+")
        self.widget.bind("<ButtonPress>", self.hide_tooltip, add="+")
        self.widget.bind("<Destroy>", self.hide_tooltip, add="+")
        self.widget.bind("<Motion>", self.move, add="+")  # update position if mouse moves

    def schedule(self, _event=None):
        """Schedule showing the tooltip after a delay."""
        if self.after_id is None:
            self.after_id = self.widget.after(self.delay, self.show_tooltip)

    def show_tooltip(self):
        """Actually create and display the tooltip."""
        if self.tooltip is not None or self.after_id is None:
            return
        self.after_id = None

        x = self.widget.winfo_rootx() + 20
        if self.above:
            y = self.widget.winfo_rooty() - self.widget.winfo_height() - 5 # FIXME
        else:
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5

        self.tooltip = tk.Toplevel(self.widget)
        self.tooltip.wm_overrideredirect(True)
        self.tooltip.wm_geometry(f"+{x}+{y}")

        label = tk.Label(
            self.tooltip,
            text=str(self.text()) if callable(self.text) else str(self.text),
            background="white",
            justify="left",
            relief="solid",
            borderwidth=1,
            padx=5,
            pady=3
        )
        label.grid(row=0, column=0)

        # Adjust position if it goes off the screen

        self.tooltip.update_idletasks()

        screen_width = self.tooltip.winfo_screenwidth()
        screen_height = self.tooltip.winfo_screenheight()
        tooltip_width = self.tooltip.winfo_width()
        tooltip_height = self.tooltip.winfo_height()

        if x + tooltip_width > screen_width:
            x = max(0, screen_width - tooltip_width)
        if y + tooltip_height > screen_height:
            y = max(0, screen_height - tooltip_height)

        self.tooltip.wm_geometry(f"+{x}+{y}")


    def hide_tooltip(self, _event=None):
        """Cancel schedule and hide tooltip if visible."""
        if self.after_id:
            self.widget.after_cancel(self.after_id)
            self.after_id = None
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

    def move(self, _event):
        """Optional: reschedule if the mouse moves inside the widget."""
        if self.tooltip is None:
            if self.after_id is not None:
                self.widget.after_cancel(self.after_id)
                self.after_id = None
            self.schedule()
