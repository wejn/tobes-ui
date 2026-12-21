"""Zoom control for X axis of a matplotlib's plot."""

import tkinter as tk
from tkinter import ttk


class XAxisZoomControl(ttk.Frame):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Zoom control for X axis of a matplotlib's plot."""

    def __init__(self, parent, canvas, ax, zoom_factor=1.5, **kwargs):
        super().__init__(parent, **kwargs)

        self._canvas = canvas
        self._ax = ax
        self._zoom_factor = zoom_factor
        self._disabled = False
        self._suppress_scroll = False

        self._full_xlim = self._ax.get_xlim()
        self._current_xlim = list(self._full_xlim)
        self._pan_start_x_px: float | None = None
        self._pan_start_xlim: tuple[float, float] | None = None
        self._pan_bbox_width: float | None = None

        self._create_widgets()
        self._update_controls_state()

    def update_limits(self, xlim=None, reset_zoom=False, redraw=False):
        """Update limits of the graph. If xlim not given, it's taken from the ax."""
        if self._disabled:
            return

        if xlim is None:
            xlim = self._ax.get_xlim()

        if reset_zoom:
            self._full_xlim = xlim
            self._current_xlim = list(self._full_xlim)
            self.cancel_pan()
        else:
            self._full_xlim = xlim
            self._current_xlim[0] = max(xlim[0], self._current_xlim[0])
            self._current_xlim[1] = min(xlim[1], self._current_xlim[1])
            if self._current_xlim[0] >= self._current_xlim[1]:
                self._current_xlim = list(self._full_xlim)

        self._clamp_limits()
        if self.showing_all:
            self.cancel_pan()
        self._update_controls_state()
        if redraw:
            self._update_plot()
        else:
            self._ax.set_xlim(self._current_xlim)

    @property
    def disabled(self):
        """Getter for disabled"""
        return self._disabled

    @disabled.setter
    def disabled(self, val):
        """Setter for disabled"""
        self._disabled = val
        if val:
            self.cancel_pan()
        self._update_controls_state()

    @property
    def is_panning(self) -> bool:
        """Whether a middle-mouse drag pan is currently active."""
        return self._pan_start_x_px is not None

    def cancel_pan(self) -> bool:
        """Cancel any active middle-mouse drag pan; return True if one was active."""
        was_panning = self.is_panning
        self._pan_start_x_px = None
        self._pan_start_xlim = None
        self._pan_bbox_width = None
        return was_panning

    def _axes_width_px(self) -> float | None:
        bbox = getattr(self._ax, 'bbox', None)
        width = getattr(bbox, 'width', None)
        if width is None:
            return None
        fwidth = float(width)
        return fwidth if fwidth > 0.0 else None

    @property
    def xlim(self):
        """Current X limit"""
        return self._current_xlim

    @property
    def _full_width(self):
        """Full width of the x-axis range."""
        return self._full_xlim[1] - self._full_xlim[0]

    @property
    def _current_width(self):
        """Current width of the visible x-axis range."""
        return self._current_xlim[1] - self._current_xlim[0]

    @property
    def _center(self):
        """Center point of current view."""
        return (self._current_xlim[0] + self._current_xlim[1]) / 2

    def _create_widgets(self):
        button_frame = ttk.Frame(self)
        button_frame.pack(side=tk.LEFT, padx=(0, 5))

        style = ttk.Style(self)
        theme_use = getattr(style, 'theme_use', None)
        btn_opts = (
            {'style': 'Toolbutton', 'width': 2}
            if callable(theme_use) and theme_use() == 'aqua'
            else {'width': 3}
        )

        self._zoom_in_btn = ttk.Button(button_frame, text="+", command=self.zoom_in, **btn_opts)
        self._zoom_in_btn.pack(side=tk.LEFT, padx=2)

        self._zoom_out_btn = ttk.Button(button_frame, text="-", command=self.zoom_out, **btn_opts)
        self._zoom_out_btn.pack(side=tk.LEFT, padx=2)

        self._scrollbar = ttk.Scale(self, from_=0, to=0, value=0, orient=tk.HORIZONTAL,
                                    command=self._on_scroll)
        self._scrollbar.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _apply_zoom(self, width_multiplier, center=None):
        """Apply zoom with given width multiplier, maintaining center point."""
        self.cancel_pan()
        if center is None:
            center = self._center

        new_width = self._current_width * width_multiplier

        if self._current_width > 0:
            ratio = (center - self._current_xlim[0]) / self._current_width
        else:
            ratio = 0.5

        self._current_xlim[0] = center - new_width * ratio
        self._current_xlim[1] = center + new_width * (1 - ratio)

        self._clamp_limits()
        self._update_plot()
        self._update_controls_state()

    def zoom_in(self, center=None):
        """Zooms in (increase magnification)."""
        if self._disabled:
            return

        self._apply_zoom(1.0 / self._zoom_factor, center)

    def zoom_out(self, center=None):
        """Zooms out (decrease magnification)."""
        if self._disabled:
            return

        self._apply_zoom(self._zoom_factor, center)

    def scroll_by(self, delta):
        """Applies scroll delta"""
        if self._disabled:
            return

        self._scrollbar.set(self._scrollbar.get() + delta)

    def _on_scroll(self, value):
        if self._disabled or self._suppress_scroll:
            return

        value = float(value)
        current_width = self._current_width # must cache, changing _current_xlim!

        scroll_range = self._full_width - current_width
        if scroll_range > 0:
            offset = (value / 100) * scroll_range
            self._current_xlim[0] = self._full_xlim[0] + offset
            self._current_xlim[1] = self._current_xlim[0] + current_width

            self._clamp_limits()
            self._update_plot()

    def _clamp_limits(self):
        current_width = self._current_width # must cache, changing _current_xlim!

        if current_width > self._full_width:
            self._current_xlim = list(self._full_xlim)
            return

        if self._current_xlim[0] < self._full_xlim[0]:
            self._current_xlim[0] = self._full_xlim[0]
            self._current_xlim[1] = self._current_xlim[0] + current_width

        if self._current_xlim[1] > self._full_xlim[1]:
            self._current_xlim[1] = self._full_xlim[1]
            self._current_xlim[0] = self._current_xlim[1] - current_width

    def _update_plot(self):
        self._ax.set_xlim(self._current_xlim)
        self._canvas.draw_idle()

    @property
    def showing_all(self):
        """Showing everything (maximally zoomed out)?"""
        return self._current_width >= self._full_width * 0.999

    def _update_controls_state(self):
        full_width = self._full_width
        current_width = self._current_width

        prev_suppress = self._suppress_scroll
        self._suppress_scroll = True
        try:
            if self._disabled or self.showing_all:
                self._zoom_out_btn.state(['disabled'])

                self._scrollbar.configure(from_=0, to=0)
                self._scrollbar.set(0)
            else:
                self._zoom_out_btn.state(['!disabled'])

                self._scrollbar.configure(from_=0, to=100)
                offset = self._current_xlim[0] - self._full_xlim[0]
                scroll_range = full_width - current_width
                value = (offset / scroll_range) * 100 if scroll_range > 0 else 0
                self._scrollbar.set(value)

            if self._disabled:
                self._zoom_in_btn.state(['disabled'])
            else:
                self._zoom_in_btn.state(['!disabled'])
        finally:
            self._suppress_scroll = prev_suppress

    def button_press_handler(self, event) -> bool:
        """Start middle-mouse horizontal drag pan when zoomed; return True if started."""
        if (
            self._disabled
            or self.showing_all
            or getattr(event, 'button', None) != 2
            or getattr(event, 'inaxes', None) is not self._ax
            or getattr(event, 'x', None) is None
        ):
            return False
        bbox_width = self._axes_width_px()
        if bbox_width is None:
            return False
        self._pan_start_x_px = float(event.x)
        self._pan_start_xlim = (float(self._current_xlim[0]), float(self._current_xlim[1]))
        self._pan_bbox_width = bbox_width
        return True

    def motion_handler(self, event) -> bool:
        """Update X limits during an active middle-mouse drag; return True if consumed."""
        if not self.is_panning:
            return False
        if self._disabled or self.showing_all:
            self.cancel_pan()
            return False
        buttons = getattr(event, 'buttons', None)
        if buttons is not None and 2 not in buttons:
            self.cancel_pan()
            return False
        x_px = getattr(event, 'x', None)
        if x_px is None or self._pan_start_xlim is None or not self._pan_bbox_width:
            return True
        start_x0, start_x1 = self._pan_start_xlim
        start_width = start_x1 - start_x0
        dx_data = -(float(x_px) - self._pan_start_x_px) * (start_width / self._pan_bbox_width)
        prev_x0, prev_x1 = self._current_xlim
        self._current_xlim = [start_x0 + dx_data, start_x1 + dx_data]
        self._clamp_limits()
        if abs(self._current_xlim[0] - prev_x0) > 1e-9 or (
            abs(self._current_xlim[1] - prev_x1) > 1e-9
        ):
            self._update_plot()
            self._update_controls_state()
        return True

    def button_release_handler(self, event) -> bool:
        """End an active middle-mouse drag pan; return True if a pan was ended."""
        if self.is_panning and getattr(event, 'button', None) == 2:
            return self.cancel_pan()
        return False

    def scroll_handler(self, event):
        """Scroll handler to use with mpl_connect"""
        if self._disabled:
            return

        if event.xdata is not None:
            if event.button == 'up':
                if event.key == 'shift':
                    quarter_w = (self._current_width / self._full_width) * (100/4)
                    self.scroll_by(quarter_w)
                else:
                    self.zoom_in(center=event.xdata)
            elif event.button == 'down':
                if event.key == 'shift':
                    quarter_w = (self._current_width / self._full_width) * (100/4)
                    self.scroll_by(-quarter_w)
                else:
                    self.zoom_out(center=event.xdata)


if __name__ == "__main__":
    # pylint: disable=invalid-name
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    import matplotlib.pyplot as plt
    import numpy as np

    def main():
        """C-style main()."""

        root = tk.Tk()
        root.title("X-Axis Zoom Control Demo")
        root.geometry("800x600")

        fig, ax = plt.subplots()
        x = np.linspace(0, 100, 1000)
        y = np.sin(x / 5) * np.exp(-x / 50)
        line, = ax.plot(x, y)
        ax.set_xlabel("X Axis")
        ax.set_ylabel("Y Axis")
        ax.set_title("Plot with X-Axis Zoom Control")
        ax.grid(True, alpha=0.3)
        ax.set_aspect('auto')

        canvas = FigureCanvasTkAgg(fig, master=root)
        canvas.draw()
        canvas_widget = canvas.get_tk_widget()
        canvas_widget.grid(row=0, column=0, sticky='nsew', padx=5, pady=5)

        zoom_control = XAxisZoomControl(root, canvas, ax)
        zoom_control.grid(row=1, column=0, sticky='ew', padx=5, pady=5)

        canvas.mpl_connect('scroll_event', zoom_control.scroll_handler)
        canvas.mpl_connect('button_press_event', zoom_control.button_press_handler)
        canvas.mpl_connect('motion_notify_event', zoom_control.motion_handler)
        canvas.mpl_connect('button_release_event', zoom_control.button_release_handler)

        def update_plot(min_=0, max_=200, reset_zoom=False):
            new_x = np.linspace(min_, max_, 1000)
            new_y = np.sin(new_x / 5) * np.exp(-new_x / 50)
            line.set_data(new_x, new_y)
            ax.relim()
            ax.autoscale_view()
            zoom_control.update_limits(xlim=(min_, max_), reset_zoom=reset_zoom, redraw=True)

        button_frame = tk.Frame(root)
        button_frame.grid(row=2, column=0, padx=10, pady=10)

        col = 0

        ttk.Button(button_frame,
                   text="Disable",
                   command=lambda: setattr(zoom_control, 'disabled', True)
        ).grid(row=0, column=col, padx=5, pady=5)
        col += 1

        ttk.Button(button_frame,
                   text="Enable",
                   command=lambda: setattr(zoom_control, 'disabled', False)
        ).grid(row=0, column=col, padx=5, pady=5)
        col += 1

        for (mi,ma) in [(0,200), (100,200), (0,100)]:
            ttk.Button(button_frame,
                       text=f"({mi}-{ma})",
                       command=lambda mi=mi, ma=ma: update_plot(min_=mi, max_=ma)
            ).grid(row=0, column=col, padx=5, pady=5)
            col += 1

            ttk.Button(button_frame,
                       text=f"({mi}-{ma}) + RZ",
                       command=lambda mi=mi, ma=ma: update_plot(min_=mi, max_=ma, reset_zoom=True)
            ).grid(row=0, column=col, padx=5, pady=5)
            col += 1

        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

        # There's some race, not sure what... this fixes it
        root.after(50, lambda: canvas_widget.grid_configure(padx=0, pady=0))

        root.mainloop()

    main()
