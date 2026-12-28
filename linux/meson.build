project('otter', version: '1.1.1')

python = import('python').find_installation('python3')
python.install_sources(
  [
    'otter/__init__.py',
    'otter/__main__.py',
    'otter/app.py',
    'otter/camera.py',
    'otter/desk_layout.py',
    'otter/mic.py',
    'otter/packages.py',
    'otter/session.py',
    'otter/settings.py',
    'otter/status.py',
  ],
  pure: true,
  subdir: 'otter',
)
python.install_sources(
  [
    'otter/ui/__init__.py',
    'otter/ui/desk.py',
    'otter/ui/settings_window.py',
    'otter/ui/sidecar_page.py',
    'otter/ui/theme.py',
    'otter/ui/widgets.py',
  ],
  pure: true,
  subdir: 'otter/ui',
)

conf = configuration_data()
conf.set('PYTHON', python.full_path())
configure_file(
  input: 'otter/otter.in',
  output: 'otter',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_data(
  'data/com.rokpolar.otter.desktop',
  install_dir: get_option('datadir') / 'applications',
)
install_data(
  'data/com.rokpolar.otter.svg',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'apps',
)

# Run through pkexec from the settings window (otter/camera.py), never while installing.
helper_dir = get_option('libexecdir') / 'otter'
install_data(
  'scripts/prepare-camera.sh',
  rename: 'prepare-camera',
  install_dir: helper_dir,
  install_mode: 'rwxr-xr-x',
)
policy_conf = configuration_data()
policy_conf.set('HELPER', get_option('prefix') / helper_dir / 'prepare-camera')
configure_file(
  input: 'data/com.rokpolar.otter.policy.in',
  output: 'com.rokpolar.otter.policy',
  configuration: policy_conf,
  install: true,
  install_dir: get_option('datadir') / 'polkit-1' / 'actions',
)

# Shared Windows/Ubuntu USB host; macOS continues to use its native package.
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/__init__.py',
    '../sidecar_host/otter_sidecar/i18n.py',
    '../sidecar_host/otter_sidecar/process.py',
    '../sidecar_host/otter_sidecar/cli.py',
  ],
  pure: true,
  subdir: 'otter_sidecar',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/locales/de.json',
    '../sidecar_host/otter_sidecar/locales/es.json',
    '../sidecar_host/otter_sidecar/locales/fr.json',
    '../sidecar_host/otter_sidecar/locales/ja.json',
    '../sidecar_host/otter_sidecar/locales/ko.json',
    '../sidecar_host/otter_sidecar/locales/pt-BR.json',
    '../sidecar_host/otter_sidecar/locales/ru.json',
    '../sidecar_host/otter_sidecar/locales/zh-Hans.json',
    '../sidecar_host/otter_sidecar/locales/zh-Hant.json',
  ],
  pure: true,
  subdir: 'otter_sidecar/locales',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/domain/__init__.py',
    '../sidecar_host/otter_sidecar/domain/errors.py',
    '../sidecar_host/otter_sidecar/domain/model.py',
    '../sidecar_host/otter_sidecar/domain/ports.py',
  ],
  pure: true,
  subdir: 'otter_sidecar/domain',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/protocol/__init__.py',
    '../sidecar_host/otter_sidecar/protocol/camera.py',
    '../sidecar_host/otter_sidecar/protocol/mic.py',
    '../sidecar_host/otter_sidecar/protocol/packets.py',
    '../sidecar_host/otter_sidecar/protocol/h264.py',
  ],
  pure: true,
  subdir: 'otter_sidecar/protocol',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/network/__init__.py',
    '../sidecar_host/otter_sidecar/network/adapter.py',
    '../sidecar_host/otter_sidecar/network/contract.py',
    '../sidecar_host/otter_sidecar/network/identity.py',
    '../sidecar_host/otter_sidecar/network/stores.py',
    '../sidecar_host/otter_sidecar/network/listener.py',
    '../sidecar_host/otter_sidecar/network/stream.py',
    '../sidecar_host/otter_sidecar/network/service.py',
    '../sidecar_host/otter_sidecar/network/discovery.py',

  ],
  pure: true,
  subdir: 'otter_sidecar/network',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/transport/__init__.py',
    '../sidecar_host/otter_sidecar/transport/adb.py',
    '../sidecar_host/otter_sidecar/transport/wifi.py',
  ],
  pure: true,
  subdir: 'otter_sidecar/transport',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/backends/__init__.py',
    '../sidecar_host/otter_sidecar/backends/pointer.py',
    '../sidecar_host/otter_sidecar/backends/gstreamer.py',
    '../sidecar_host/otter_sidecar/backends/ffmpeg.py',
    '../sidecar_host/otter_sidecar/backends/dbus.py',
    '../sidecar_host/otter_sidecar/backends/gnome.py',
    '../sidecar_host/otter_sidecar/backends/pipewire.py',
    '../sidecar_host/otter_sidecar/backends/playout.py',
    '../sidecar_host/otter_sidecar/backends/x11.py',
    '../sidecar_host/otter_sidecar/backends/v4l2.py',
    '../sidecar_host/otter_sidecar/backends/virtual_monitor.py',
    '../sidecar_host/otter_sidecar/backends/win32.py',
    '../sidecar_host/otter_sidecar/backends/windows.py',
    '../sidecar_host/otter_sidecar/backends/windows_pen.py',
  ],
  pure: true,
  subdir: 'otter_sidecar/backends',
)
python.install_sources(
  [
    '../sidecar_host/otter_sidecar/application/__init__.py',
    '../sidecar_host/otter_sidecar/application/camera.py',
    '../sidecar_host/otter_sidecar/application/diagnostics.py',
    '../sidecar_host/otter_sidecar/application/media.py',
    '../sidecar_host/otter_sidecar/application/mic.py',
    '../sidecar_host/otter_sidecar/application/streaming.py',
    '../sidecar_host/otter_sidecar/application/video_sender.py',
    '../sidecar_host/otter_sidecar/application/controller.py',
  ],
  pure: true,
  subdir: 'otter_sidecar/application',
)
install_data('../docs/SIDECAR-HOSTS.md', install_dir: get_option('datadir') / 'doc' / 'otter')
