"""Native GTK shell for the same USB host and settings used by Windows."""

import json
import subprocess
import threading
from pathlib import Path

from gi.repository import Adw, GLib, Gtk
from otter_sidecar.model import Options
from otter_sidecar.session import HostController


class SidecarPage(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.ready, self.active, self.debounce, self.closed = False, False, 0, False
        config = Path(GLib.get_user_config_dir())
        self.settings_path = config / "otter" / "sidecar.json"
        # Settings saved before the app was renamed from MyApp; read once, then saved under otter.
        self.legacy_settings_path = config / "myapp" / "sidecar.json"
        self.controller = HostController(lambda event: GLib.idle_add(self._apply, event))
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=24,
            margin_top=24,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
        )
        title = Gtk.Label(label="사이드카", xalign=0)
        title.add_css_class("title-1")
        content.append(title)
        status = Adw.PreferencesGroup(title="연결 상태")
        self.status_row = Adw.ActionRow(
            title="일시 정지됨", subtitle="다시 시작하면 태블릿을 자동으로 찾습니다."
        )
        self.status_row.set_subtitle_lines(0)
        self.spinner = Gtk.Spinner(valign=Gtk.Align.CENTER)
        self.status_row.add_prefix(self.spinner)
        self.toggle = Gtk.Button(label="다시 시작", valign=Gtk.Align.CENTER)
        self.toggle.add_css_class("suggested-action")
        self.toggle.connect("clicked", self._toggle)
        self.status_row.add_suffix(self.toggle)
        status.add(self.status_row)
        self.stats = Adw.ActionRow(title="영상 정보", visible=False)
        status.add(self.stats)
        content.append(status)
        links = Gtk.Box(spacing=8)
        settings = Gtk.Button(label="디스플레이 설정 열기")
        settings.connect("clicked", self._open_settings)
        links.append(settings)
        content.append(links)
        displays = Adw.PreferencesGroup(title="디스플레이")
        self.mode = self._combo(
            displays, "화면 모드", ["화면 확장", "화면 미러링"], ["extend", "mirror"]
        )
        self.mode_hint = Gtk.Label(xalign=0, wrap=True)
        self.mode_hint.add_css_class("dim-label")
        displays.set_description(
            "태블릿을 두 번째 화면으로 쓰거나 컴퓨터의 기본 화면을 표시합니다."
        )
        self.position = self._combo(
            displays,
            "태블릿 배치",
            ["컴퓨터 왼쪽", "컴퓨터 오른쪽", "컴퓨터 위쪽", "컴퓨터 아래쪽"],
            ["left", "right", "above", "below"],
        )
        self.position.set_selected(1)
        content.append(displays)
        content.append(self.mode_hint)
        quality = Adw.PreferencesGroup(
            title="화면 품질", description="변경하면 이전 연결을 정리한 뒤 다시 연결합니다."
        )
        self.resolution = self._combo(
            quality,
            "해상도",
            ["태블릿 설정 따르기", "1920 × 1200", "1600 × 1000", "1280 × 800"],
            ["followTablet", "1920x1200", "1600x1000", "1280x800"],
        )
        self.fps = self._combo(
            quality, "프레임", ["태블릿 설정 따르기", "60 fps", "30 fps"], [0, 60, 30]
        )
        self.bitrate = self._combo(
            quality, "화질", ["태블릿 설정 따르기", "8 Mbps", "18 Mbps", "30 Mbps"], [0, 8, 18, 30]
        )
        content.append(quality)
        transport = Adw.PreferencesGroup(
            title="연결 방식",
            description="Ubuntu 호스트는 ADB를 사용합니다. 태블릿의 개발자 옵션에서 USB 디버깅을 켜 주세요.",
        )
        transport.add(Adw.ActionRow(title="USB 연결", subtitle="ADB · USB 디버깅"))
        self.input_enabled = Adw.SwitchRow(
            title="터치·펜을 포인터로 사용",
            subtitle="필압·기울기는 Mac에서 지원합니다.",
            active=True,
        )
        self.input_enabled.connect("notify::active", self._changed)
        transport.add(self.input_enabled)
        content.append(transport)
        help_group = Adw.PreferencesGroup()
        help_row = Adw.ExpanderRow(title="태블릿 연결 방법과 설치 안내")
        help_row.add_row(
            Adw.ActionRow(
                title="1. 필요한 패키지 설치",
                subtitle="adb, python3-gi, gir1.2-gstreamer-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base/good/bad/ugly, gstreamer1.0-x",
            )
        )
        help_row.add_row(
            Adw.ActionRow(
                title="2. Android 태블릿 연결",
                subtitle="USB로 태블릿 한 대를 연결하고 디버깅을 허용한 뒤 Otter의 사이드카 화면을 여세요.",
            )
        )
        help_row.add_row(
            Adw.ActionRow(
                title="3. 다시 시작",
                subtitle="GNOME Wayland는 확장 화면을 직접 생성합니다. X11은 미리 구성한 VIRTUAL/DUMMY 출력이 필요합니다.",
            )
        )
        help_row.add_row(
            Adw.ActionRow(
                title="권한과 호환성",
                subtitle="시스템의 화면 공유 표시를 유지합니다. 공유 종료, 권한 거절, 지원하지 않는 환경은 연결 상태에 표시합니다.",
            )
        )
        help_group.add(help_row)
        content.append(help_group)
        clamp = Adw.Clamp(maximum_size=780, tightening_threshold=560)
        clamp.set_child(content)
        self.set_child(clamp)
        self._load()
        self.ready = True
        self._update_mode()

    def _combo(self, group, title, labels, values):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(labels))
        row.values = values
        row.connect("notify::selected", self._changed)
        group.add(row)
        return row

    def _options(self):
        return Options(
            mode=self.mode.values[self.mode.get_selected()],
            position=self.position.values[self.position.get_selected()],
            resolution=self.resolution.values[self.resolution.get_selected()],
            fps=self.fps.values[self.fps.get_selected()],
            bitrate=self.bitrate.values[self.bitrate.get_selected()],
            input_enabled=self.input_enabled.get_active(),
        )

    def _load(self):
        try:
            path = self.settings_path
            if not path.exists() and self.legacy_settings_path.exists():
                path = self.legacy_settings_path
            values = Options.parse(json.loads(path.read_text()))
            for key in ("mode", "position", "resolution", "fps", "bitrate"):
                row, value = getattr(self, key), getattr(values, key)
                row.set_selected(row.values.index(value))
            self.input_enabled.set_active(values.input_enabled)
        except (OSError, ValueError, TypeError):
            pass

    def _changed(self, *_):
        if not self.ready or self.closed:
            return
        self._update_mode()
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.settings_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._options().__dict__, ensure_ascii=False))
            temporary.replace(self.settings_path)
        except OSError:
            self.status_row.set_subtitle("설정을 저장할 수 없어요. 이번 연결에는 적용됩니다.")
        if self.active:
            self.status_row.set_title("화면 공유 준비 중")
            self.status_row.set_subtitle("화면 설정을 적용하고 있어요…")
            self.spinner.start()
            if self.debounce:
                GLib.source_remove(self.debounce)
            self.debounce = GLib.timeout_add(350, self._restart)

    def _update_mode(self):
        extend = self.mode.values[self.mode.get_selected()] == "extend"
        self.position.set_visible(extend)
        self.mode_hint.set_text(
            "GNOME Wayland에서는 가상 모니터를 만들고 연결 종료 시 제거합니다."
            if extend
            else "컴퓨터의 기본 화면을 태블릿에 표시합니다."
        )

    def _restart(self):
        self.debounce = 0
        if self.active and not self.closed:
            self.controller.start(self._options())
        return GLib.SOURCE_REMOVE

    def _toggle(self, _button):
        if self.debounce:
            GLib.source_remove(self.debounce)
            self.debounce = 0
        self.active = not self.active
        if self.active:
            self.controller.start(self._options())
        else:
            self.controller.pause()

    def _apply(self, event):
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.active = event.get("active", self.active)
        self.status_row.set_title(event["title"])
        self.status_row.set_subtitle(event["detail"])
        self.toggle.set_label("일시 정지" if self.active else "다시 시작")
        self.spinner.set_spinning(event["state"] == "preparing")
        self.stats.set_visible(event.get("width", 0) > 0)
        if event.get("width", 0) > 0:
            self.stats.set_subtitle(
                f"{event['width']} × {event['height']} · {event['measuredFps']} fps · {event['bitrate']} Mbps"
            )
        return GLib.SOURCE_REMOVE

    def _open_settings(self, _button):
        try:
            subprocess.Popen(
                ["gnome-control-center", "display"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.status_row.set_subtitle(
                "디스플레이 설정을 열 수 없어요. 시스템 설정에서 직접 여세요."
            )

    def close(self, application=None):
        self.closed = True
        if self.debounce:
            GLib.source_remove(self.debounce)
        self.controller.close(wait=False)
        if application:
            # Keep GLib alive until the worker has restored the display layout.
            application.hold()

            def finish():
                self.controller.thread.join(timeout=15)

                def release():
                    application.release()
                    return GLib.SOURCE_REMOVE

                GLib.idle_add(release)

            threading.Thread(target=finish, daemon=True).start()
