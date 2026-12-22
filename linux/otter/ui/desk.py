"""The picture that is the app: this PC and the tablet. Drag the tablet beside the PC to extend, onto
it to mirror. Arrow keys and M do the same."""

import math

from gi.repository import Adw, Gdk, Gtk, Pango, PangoCairo
from otter_sidecar.i18n import _

from ..desk_layout import COMPUTER, STAGE, TABLET, place
from ..status import OUTLINE_STEPS, Step, arrangement
from .theme import rgb
from .widgets import name

KEYS = {
    Gdk.KEY_Left: "left",
    Gdk.KEY_Right: "right",
    Gdk.KEY_Up: "above",
    Gdk.KEY_Down: "below",
}
# The last one is what the M key types with a Korean layout.
MIRROR_KEYS = (Gdk.KEY_m, Gdk.KEY_M, Gdk.KEY_Hangul_EU)


def rounded(ctx, x: float, y: float, width: float, height: float, radius: float) -> None:
    ctx.new_sub_path()
    ctx.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    ctx.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    ctx.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    ctx.arc(x + radius, y + radius, radius, math.pi, math.pi * 1.5)
    ctx.close_path()


class Desk(Gtk.DrawingArea):
    def __init__(self, arranged):
        super().__init__(
            content_width=STAGE[0],
            content_height=STAGE[1],
            focusable=True,
            accessible_role=Gtk.AccessibleRole.GROUP,
        )
        self.arranged = arranged
        self.step, self.mode, self.side, self.wifi = Step.WAITING, "extend", "right", False
        self.layout = place(self.step, self.mode, self.side)
        self.spots = (*self.layout.computer, *self.layout.tablet)
        self.start = self.spots
        self.dragging = False
        self.flow = 0.0
        self.flow_tick = 0
        self.animation = Adw.TimedAnimation(
            widget=self,
            value_from=0,
            value_to=1,
            duration=420,
            easing=Adw.Easing.EASE_OUT_CUBIC,
            target=Adw.CallbackAnimationTarget.new(self._moved),
        )
        self.set_draw_func(lambda _area, ctx, _width, _height: self.draw(ctx))
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_args: self.queue_draw())

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("notify::is-focus", lambda *_args: self.queue_draw())
        self.add_controller(focus)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        self.show_step(self.step, self.mode, self.side, self.wifi)

    def show_step(self, step: Step, mode: str, side: str, wifi: bool) -> None:
        self.step, self.mode, self.side, self.wifi = step, mode, side, wifi
        layout = place(step, mode, side)
        if layout != self.layout:
            self.layout = layout
            if not self.dragging:
                self._settle()
        flowing = self._has_rope() and step == Step.CONNECTING
        if flowing and not self.flow_tick and Adw.get_enable_animations(self):
            self.flow_tick = self.add_tick_callback(self._flow)
        elif not flowing and self.flow_tick:
            self.remove_tick_callback(self.flow_tick)
            self.flow_tick = 0
        keys = _("Arrow keys move it. M turns mirroring on and off.")
        name(self, f"{arrangement(mode, side)}. {keys}")
        self.queue_draw()

    def arrange(self, mode: str, side: str) -> None:
        if self.step != Step.CONNECTING:
            self.arranged(mode, side)

    # Movement

    def _settle(self) -> None:
        self.start = self.spots
        self.animation.play()

    def _moved(self, value: float) -> None:
        target = (*self.layout.computer, *self.layout.tablet)
        self.spots = tuple(a + (b - a) * value for a, b in zip(self.start, target))
        self.queue_draw()

    def _flow(self, _widget, clock) -> bool:
        self.flow = clock.get_frame_time() / 700_000 % 1
        self.queue_draw()
        return True

    def _key(self, _controller, key: int, _code: int, modifiers) -> bool:
        if modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        if key in KEYS:
            self.arrange("extend", KEYS[key])
        elif key in MIRROR_KEYS:
            self.arrange("extend" if self.mode == "mirror" else "mirror", self.side)
        else:
            return False
        return True

    def _drag_begin(self, gesture, x: float, y: float) -> None:
        inside = (
            abs(x - self.spots[2]) < TABLET[0] / 2 and abs(y - self.spots[3]) < TABLET[1] / 2
        )
        if not inside or self.step == Step.CONNECTING:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.animation.skip()
        self.dragging = True

    def _drag_update(self, _gesture, dx: float, dy: float) -> None:
        if self.dragging:
            x, y = self.layout.tablet
            self.spots = (*self.layout.computer, x + dx, y + dy)
            self.queue_draw()

    def _drag_end(self, _gesture, dx: float, dy: float) -> None:
        if not self.dragging:
            return
        self.dragging = False
        if abs(dx) + abs(dy) > 3:
            side = self.layout.drop(self.layout.tablet[0] + dx, self.layout.tablet[1] + dy)
            self.arrange("extend" if side else "mirror", side or self.side)
        self._settle()

    # Drawing

    def _has_rope(self) -> bool:
        return self.step == Step.ASKING or (
            self.step == Step.CONNECTING and self.mode == "extend"
        )

    def draw(self, ctx) -> None:
        ctx.set_source_rgb(*rgb("water"))
        ctx.paint()
        self._wave(ctx)
        ctx.save()
        ctx.translate(self.spots[0], self.spots[1])
        self._computer(ctx)
        ctx.restore()
        if self._has_rope():
            self._rope(ctx)
        if self.step == Step.LOST:
            self._cut(ctx)
        ctx.save()
        ctx.translate(self.spots[2], self.spots[3])
        self._tablet(ctx)
        ctx.restore()

    def _wave(self, ctx) -> None:
        ctx.set_source_rgb(*rgb("water_deep"))
        ctx.move_to(-10, 236)
        for index in range(9):
            # One quadratic arc of the wave, written as the cubic cairo needs.
            x, peak = -10 + index * 76, 249 if index % 2 == 0 else 223
            middle = 236 + (peak - 236) * 2 / 3
            ctx.curve_to(x + 76 / 3, middle, x + 152 / 3, middle, x + 76, 236)
        ctx.line_to(674, 300)
        ctx.line_to(-10, 300)
        ctx.close_path()
        ctx.fill()

    def _computer(self, ctx) -> None:
        width, height = COMPUTER
        ctx.set_source_rgb(*rgb("foam"))
        if self.layout.stand:
            ctx.move_to(-17, 66)
            ctx.line_to(17, 66)
            ctx.line_to(22, 91)
            ctx.line_to(-22, 91)
            ctx.close_path()
            rounded(ctx, -46, 90, 92, 8, 4)
            ctx.fill()
        rounded(ctx, -width / 2, -height / 2, width, height, 6)
        ctx.fill_preserve()
        ctx.save()
        ctx.clip()
        ctx.set_source_rgba(*rgb("on_foam"), 0.2)
        ctx.rectangle(-width / 2, -height / 2, width, 13)
        rounded(ctx, -44, 47, 88, 13, 4)
        ctx.fill()
        ctx.restore()
        self._text(ctx, _("PC"), "on_foam")

    def _tablet(self, ctx) -> None:
        width, height = TABLET
        outline = self.step in OUTLINE_STEPS
        mirror = self.mode == "mirror" and not outline and self.step != Step.ASKING
        fill = "water" if outline else "foam" if mirror else "kelp"
        ink = "kelp" if outline else "on_foam" if mirror else "on_kelp"
        rounded(ctx, -width / 2, -height / 2, width, height, 6)
        opacity = 0.5 if self.step == Step.PAUSED else 1
        ctx.set_source_rgba(*rgb(fill), opacity)
        ctx.fill_preserve()
        ctx.set_source_rgba(*rgb("water" if mirror else "kelp"), opacity)
        ctx.set_line_width(2)
        ctx.set_dash([5, 5] if outline else [])
        ctx.stroke()
        ctx.set_dash([])
        self._text(ctx, _("Tablet"), ink)
        if not outline and self.step != Step.ASKING:
            self._pen(ctx, ink)
        if self.has_visible_focus():
            rounded(ctx, -width / 2 - 6, -height / 2 - 6, width + 12, height + 12, 11)
            ctx.set_source_rgb(*rgb("on_water"))
            ctx.stroke()

    def _pen(self, ctx, ink: str) -> None:
        ctx.set_source_rgb(*rgb(ink))
        ctx.set_line_width(2)
        ctx.set_line_cap(1)  # Round
        ctx.move_to(-30, 20)
        x = -30
        for width, peak in ((13, -7), (12, 6), (10, -5), (12, 5), (14, -4)):
            ctx.curve_to(x + width / 3, 20 + peak, x + width * 2 / 3, 20 + peak, x + width, 18)
            x += width
        ctx.stroke()

    def _rope(self, ctx) -> None:
        """Dots over Wi-Fi, dashes over a cable. It flows while the screen is on its way."""
        dots = self.wifi or self.step == Step.ASKING
        dash = [0.1, 9] if dots else [7, 8]
        ctx.set_source_rgb(*rgb("on_water"))
        ctx.set_line_width(5 if dots else 3)
        ctx.set_line_cap(1)
        ctx.set_dash(dash, -sum(dash) * self.flow if self.step == Step.CONNECTING else 0)
        ctx.move_to(*self.layout.rope_from)
        ctx.line_to(*self.layout.rope_to)
        ctx.stroke()
        ctx.set_dash([])

    def _cut(self, ctx) -> None:
        (x1, y1), (x2, y2) = self.layout.rope_from, self.layout.rope_to
        x, y = (x1 + x2) / 2, (y1 + y2) / 2
        ctx.set_source_rgb(*rgb("urchin_on_water"))
        ctx.set_line_width(4)
        ctx.set_line_cap(1)
        for direction in (1, -1):
            ctx.move_to(x - 8, y - 8 * direction)
            ctx.line_to(x + 8, y + 8 * direction)
        ctx.stroke()

    def _text(self, ctx, text: str, ink: str) -> None:
        layout = self.create_pango_layout(text)
        layout.set_font_description(Pango.FontDescription("Semi-Bold 9.75"))
        width, height = layout.get_pixel_size()
        ctx.set_source_rgb(*rgb(ink))
        ctx.move_to(-width / 2, -height / 2)
        PangoCairo.show_layout(ctx, layout)
